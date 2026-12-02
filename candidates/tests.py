import re

from django.contrib.auth import get_user_model
from django.core import mail
from django.core.cache import cache
from django.test import TestCase
from rest_framework.test import APIClient

from .accounts import get_or_create_verified_candidate, issue_tokens
from .emails import canonical_email
from .models import Candidate, EmailOTP
from .otp import OTP_MAX_ATTEMPTS

STRONG_PASSWORD = "plum-orbit-7-lantern"


class CanonicalEmailTests(TestCase):
    def test_strips_plus_tag_and_case(self):
        self.assertEqual(canonical_email(" Jane+Jobs@Example.com "), "jane@example.com")

    def test_gmail_dots_and_googlemail(self):
        self.assertEqual(canonical_email("Jane.Doe+x@googlemail.com"), "janedoe@gmail.com")

    def test_dots_kept_for_other_domains(self):
        self.assertEqual(canonical_email("jane.doe@example.com"), "jane.doe@example.com")


class CandidateAuthTests(TestCase):
    def setUp(self):
        cache.clear()  # reset auth throttling between tests
        self.client = APIClient()

    def request_code(self, email="jane@example.com"):
        res = self.client.post("/api/v1/candidates/auth/otp/request", {"email": email})
        self.assertEqual(res.status_code, 202, res.data)
        return re.search(r"\b(\d{6})\b", mail.outbox[-1].subject).group(1)

    def verify(self, code, email="jane@example.com", **extra):
        return self.client.post(
            "/api/v1/candidates/auth/otp/verify", {"email": email, "code": code, **extra}
        )

    def test_code_registers_new_account_without_password(self):
        code = self.request_code("Jane@Example.com")
        self.assertEqual(mail.outbox[-1].to, ["jane@example.com"])

        res = self.verify(code, full_name="Jane Doe")

        self.assertEqual(res.status_code, 200, res.data)
        self.assertIn("access", res.data)
        self.assertEqual(res.data["candidate"]["full_name"], "Jane Doe")
        self.assertFalse(res.data["candidate"]["has_password"])
        candidate = Candidate.objects.get(email="jane@example.com")
        self.assertIsNotNone(candidate.user)
        self.assertIsNotNone(candidate.email_verified_at)
        self.assertEqual(candidate.email_canonical, "jane@example.com")

    def test_code_links_account_to_candidate_who_applied_before_accounts(self):
        legacy = Candidate.objects.create(full_name="Old Applicant", email="old@example.com")
        code = self.request_code("old@example.com")

        res = self.verify(code, email="old@example.com", full_name="Ignored")

        self.assertEqual(res.status_code, 200, res.data)
        legacy.refresh_from_db()
        self.assertIsNotNone(legacy.user)
        self.assertEqual(legacy.full_name, "Old Applicant")
        self.assertEqual(Candidate.objects.count(), 1)

    def test_code_is_single_use(self):
        code = self.request_code()
        self.assertEqual(self.verify(code).status_code, 200)
        self.assertEqual(self.verify(code).status_code, 400)

    def test_wrong_guesses_lock_the_code(self):
        code = self.request_code()
        wrong = "000000" if code != "000000" else "111111"
        for _ in range(OTP_MAX_ATTEMPTS):
            self.assertEqual(self.verify(wrong).status_code, 400)
        self.assertEqual(self.verify(code).status_code, 400)

    def test_new_code_supersedes_old_and_resend_has_cooldown(self):
        first = self.request_code()
        res = self.client.post("/api/v1/candidates/auth/otp/request", {"email": "jane@example.com"})
        self.assertEqual(res.status_code, 429)

        EmailOTP.objects.update(created_at="2000-01-01T00:00:00Z")
        second = self.request_code()
        if first != second:
            self.assertEqual(self.verify(first).status_code, 400)
        self.assertEqual(self.verify(second).status_code, 200)

    def test_password_login(self):
        candidate = get_or_create_verified_candidate("jane@example.com", "Jane")
        candidate.user.set_password(STRONG_PASSWORD)
        candidate.user.save()

        ok = self.client.post(
            "/api/v1/candidates/auth/login",
            {"email": "JANE@example.com", "password": STRONG_PASSWORD},
        )
        bad = self.client.post(
            "/api/v1/candidates/auth/login", {"email": "jane@example.com", "password": "nope"}
        )
        missing = self.client.post(
            "/api/v1/candidates/auth/login", {"email": "who@example.com", "password": "nope"}
        )

        self.assertEqual(ok.status_code, 200, ok.data)
        self.assertTrue(ok.data["candidate"]["has_password"])
        self.assertEqual(bad.status_code, 401)
        self.assertEqual(missing.status_code, 401)
        self.assertEqual(bad.data["detail"], missing.data["detail"])

    def test_me_lists_applications_and_requires_candidate(self):
        self.assertEqual(self.client.get("/api/v1/candidates/me").status_code, 401)

        staff = get_user_model().objects.create_user("recruiter", password="x", is_staff=True)
        from rest_framework_simplejwt.tokens import RefreshToken

        self.client.credentials(
            HTTP_AUTHORIZATION=f"Bearer {RefreshToken.for_user(staff).access_token}"
        )
        self.assertEqual(self.client.get("/api/v1/candidates/me").status_code, 403)

        candidate = get_or_create_verified_candidate("jane@example.com", "Jane")
        self.client.credentials(
            HTTP_AUTHORIZATION=f"Bearer {issue_tokens(candidate, 'otp')['access']}"
        )
        res = self.client.get("/api/v1/candidates/me")
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.data["email"], "jane@example.com")
        self.assertEqual(res.data["applications"], [])


class SetPasswordTests(TestCase):
    def setUp(self):
        self.client = APIClient()
        self.candidate = get_or_create_verified_candidate("jane@example.com", "Jane")

    def sign_in(self, method):
        self.client.credentials(
            HTTP_AUTHORIZATION=f"Bearer {issue_tokens(self.candidate, method)['access']}"
        )

    def set_password(self, **body):
        return self.client.post("/api/v1/candidates/me/password", body)

    def test_first_password_and_validation(self):
        self.sign_in("otp")
        self.assertEqual(self.set_password(password="123").status_code, 400)
        res = self.set_password(password=STRONG_PASSWORD)
        self.assertEqual(res.status_code, 200, res.data)
        self.assertTrue(res.data["has_password"])

    def test_change_needs_current_password_unless_signed_in_with_code(self):
        self.candidate.user.set_password(STRONG_PASSWORD)
        self.candidate.user.save()

        self.sign_in("password")
        self.assertEqual(self.set_password(password="new-" + STRONG_PASSWORD).status_code, 400)
        res = self.set_password(password="new-" + STRONG_PASSWORD, current_password=STRONG_PASSWORD)
        self.assertEqual(res.status_code, 200, res.data)

        # Forgot password: signing in with an emailed code allows a reset.
        self.sign_in("otp")
        self.assertEqual(self.set_password(password="reset-" + STRONG_PASSWORD).status_code, 200)
        self.candidate.user.refresh_from_db()
        self.assertTrue(self.candidate.user.check_password("reset-" + STRONG_PASSWORD))
