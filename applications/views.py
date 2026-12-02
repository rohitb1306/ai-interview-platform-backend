from django.contrib.auth import password_validation
from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from rest_framework import status
from rest_framework.parsers import FormParser, MultiPartParser
from rest_framework.response import Response
from rest_framework.views import APIView

from candidates.accounts import IsCandidate, candidate_for
from jobs.models import JobPosition

from .dedup import hash_uploaded_file
from .models import Application
from .serializers import ApplicationResponseSerializer, ApplySerializer
from .tasks import parse_and_screen_resume

ALREADY_APPLIED = "You've already applied for this role."
SAME_RESUME = "This resume has already been submitted for this role."
SAME_INBOX = "An application from this email address already exists for this role."


def _conflict(message):
    return Response({"detail": message}, status=status.HTTP_409_CONFLICT)


class ApplyView(APIView):
    """Submit an application as the signed-in candidate.

    The candidate signs in (or registers) with an emailed code first; if their
    account has no password yet, they must set one with this request.
    """

    parser_classes = [MultiPartParser, FormParser]
    permission_classes = [IsCandidate]

    def post(self, request):
        serializer = ApplySerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        candidate = candidate_for(request.user)
        user = request.user

        new_password = None
        if not user.has_usable_password():
            new_password = data.get("password")
            if not new_password:
                return Response(
                    {"password": ["Create a password to finish your application."]},
                    status=status.HTTP_400_BAD_REQUEST,
                )
            try:
                password_validation.validate_password(new_password, user)
            except ValidationError as exc:
                return Response({"password": exc.messages}, status=status.HTTP_400_BAD_REQUEST)

        job_position = JobPosition.objects.get(id=data["job_id"])
        same_job = Application.objects.filter(job_position=job_position)
        if same_job.filter(candidate=candidate).exists():
            return _conflict(ALREADY_APPLIED)
        resume_hash = hash_uploaded_file(data["resume_file"])
        if same_job.filter(resume_hash=resume_hash).exists():
            return _conflict(SAME_RESUME)
        if (
            candidate.email_canonical
            and same_job.filter(candidate__email_canonical=candidate.email_canonical).exists()
        ):
            return _conflict(SAME_INBOX)

        try:
            with transaction.atomic():
                if new_password:
                    user.set_password(new_password)
                    user.save(update_fields=["password"])
                full_name = (data.get("full_name") or "").strip()
                if full_name and full_name != candidate.full_name:
                    candidate.full_name = full_name
                    candidate.save(update_fields=["full_name"])
                application = Application.objects.create(
                    candidate=candidate,
                    job_position=job_position,
                    resume_file=data["resume_file"],
                    resume_hash=resume_hash,
                )
                transaction.on_commit(lambda: parse_and_screen_resume.delay(str(application.id)))
        except IntegrityError:
            # Lost a race with a concurrent submission of the same application.
            return _conflict(ALREADY_APPLIED)

        response = ApplicationResponseSerializer(
            {
                "message": "Application received. Verification in progress.",
                "application_id": application.id,
            }
        )
        return Response(response.data, status=status.HTTP_202_ACCEPTED)
