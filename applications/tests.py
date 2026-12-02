import shutil
import tempfile
from datetime import timedelta
from unittest import mock

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from rest_framework.test import APIClient

from candidates.accounts import get_or_create_verified_candidate, issue_tokens
from jobs.models import JobPosition

from .models import Application, ApplicationStatus
from .tasks import parse_and_screen_resume
from .views import ALREADY_APPLIED, SAME_INBOX, SAME_RESUME

STRONG_PASSWORD = "plum-orbit-7-lantern"
RESUME_TEXT = "Senior Python engineer with ten years of Django experience. " * 10

_media_root = tempfile.mkdtemp()


def resume(content=b"%PDF-1.4 resume A", name="cv.pdf"):
    return SimpleUploadedFile(name, content, content_type="application/pdf")


@override_settings(MEDIA_ROOT=_media_root)
class ApplyTests(TestCase):
    @classmethod
    def tearDownClass(cls):
        super().tearDownClass()
        shutil.rmtree(_media_root, ignore_errors=True)

    def setUp(self):
        self.job = JobPosition.objects.create(title="Backend Engineer", raw_jd_text="Django")
        self.other_job = JobPosition.objects.create(title="Data Engineer", raw_jd_text="SQL")
        delay = mock.patch("applications.views.parse_and_screen_resume.delay")
        self.delay = delay.start()
        self.addCleanup(delay.stop)

    def client_for(self, email, password=STRONG_PASSWORD):
        candidate = get_or_create_verified_candidate(email, "Jane")
        if password:
            candidate.user.set_password(password)
            candidate.user.save()
        client = APIClient()
        client.credentials(HTTP_AUTHORIZATION=f"Bearer {issue_tokens(candidate, 'otp')['access']}")
        return client

    def apply(self, client, job=None, file=None, **extra):
        return client.post(
            "/api/v1/applications/apply",
            {"job_id": str((job or self.job).id), "resume_file": file or resume(), **extra},
            format="multipart",
        )

    def test_requires_signed_in_candidate(self):
        res = self.apply(APIClient())
        self.assertEqual(res.status_code, 401)
        self.assertEqual(Application.objects.count(), 0)

    def test_new_account_must_set_password_when_applying(self):
        client = self.client_for("jane@example.com", password=None)

        self.assertEqual(self.apply(client).status_code, 400)
        self.assertEqual(self.apply(client, password="123").status_code, 400)
        self.assertEqual(Application.objects.count(), 0)

        with self.captureOnCommitCallbacks(execute=True):
            res = self.apply(client, password=STRONG_PASSWORD, full_name="Jane Doe")

        self.assertEqual(res.status_code, 202, res.data)
        application = Application.objects.get()
        self.assertTrue(application.candidate.user.check_password(STRONG_PASSWORD))
        self.assertEqual(application.candidate.full_name, "Jane Doe")
        self.assertEqual(len(application.resume_hash), 64)
        self.delay.assert_called_once_with(str(application.id))

    def test_same_candidate_cannot_apply_twice_to_same_role(self):
        client = self.client_for("jane@example.com")
        self.assertEqual(self.apply(client).status_code, 202)

        res = self.apply(client, file=resume(b"%PDF-1.4 a different resume"))

        self.assertEqual(res.status_code, 409)
        self.assertEqual(res.data["detail"], ALREADY_APPLIED)
        self.assertEqual(self.apply(client, job=self.other_job).status_code, 202)

    def test_same_resume_file_from_another_email_is_rejected(self):
        self.assertEqual(self.apply(self.client_for("jane@example.com")).status_code, 202)

        res = self.apply(self.client_for("jane.second@example.com"))

        self.assertEqual(res.status_code, 409)
        self.assertEqual(res.data["detail"], SAME_RESUME)

    def test_alias_of_same_inbox_is_rejected(self):
        self.assertEqual(self.apply(self.client_for("jane.doe@gmail.com")).status_code, 202)

        res = self.apply(
            self.client_for("JaneDoe+again@gmail.com"), file=resume(b"%PDF-1.4 tweaked")
        )

        self.assertEqual(res.status_code, 409)
        self.assertEqual(res.data["detail"], SAME_INBOX)


@override_settings(MEDIA_ROOT=_media_root)
class ScreeningDuplicateTests(TestCase):
    def setUp(self):
        self.job = JobPosition.objects.create(title="Backend Engineer", raw_jd_text="Django")

    def make_application(self, email, age_minutes=0):
        candidate = get_or_create_verified_candidate(email, "Jane")
        application = Application.objects.create(
            candidate=candidate, job_position=self.job, resume_file=resume(email.encode())
        )
        Application.objects.filter(id=application.id).update(
            created_at=application.created_at - timedelta(minutes=age_minutes)
        )
        return application

    def screen(self, application, text):
        with (
            mock.patch("applications.tasks.extract_resume_text", return_value=text),
            mock.patch("applications.tasks.get_llm") as get_llm,
            mock.patch("applications.tasks.dispatch_invite_email"),
            mock.patch("applications.tasks.dispatch_rejection_email"),
        ):
            get_llm.return_value.embed.return_value = [1.0, 0.0]
            get_llm.return_value.analyze_resume.return_value = {"skill_coverage_ratio": 0}
            parse_and_screen_resume(str(application.id))
        application.refresh_from_db()
        return get_llm

    def test_same_text_from_another_candidate_is_held_without_llm_calls(self):
        first = self.make_application("jane@example.com", age_minutes=5)
        second = self.make_application("someone.else@example.com")
        self.screen(first, RESUME_TEXT)

        # Re-exported file: different bytes, same text with different spacing/case.
        get_llm = self.screen(second, RESUME_TEXT.upper().replace(" ", "  "))

        self.assertEqual(second.status, ApplicationStatus.DUPLICATE)
        self.assertEqual(second.duplicate_of_id, first.id)
        self.assertIsNone(second.match_score)
        get_llm.assert_not_called()
        self.assertEqual(second.tokens.count(), 0)

    def test_short_or_empty_text_is_not_compared(self):
        first = self.make_application("jane@example.com", age_minutes=5)
        second = self.make_application("someone.else@example.com")
        self.screen(first, "")

        self.screen(second, "")

        self.assertNotEqual(second.status, ApplicationStatus.DUPLICATE)
        self.assertIsNone(second.text_hash)
