from django.contrib.auth import get_user_model
from django.db import transaction
from django.utils import timezone
from rest_framework.permissions import BasePermission
from rest_framework_simplejwt.tokens import RefreshToken

from .emails import canonical_email, normalize_email
from .models import Candidate


def find_candidate(email: str):
    return (
        Candidate.objects.select_related("user")
        .filter(email__iexact=normalize_email(email))
        .first()
    )


def get_or_create_verified_candidate(email: str, full_name: str = "") -> Candidate:
    """Return the candidate for a just-verified email, creating the account if needed.

    Candidates who applied before accounts existed get a login account linked here.
    New accounts have no password until the candidate sets one.
    """
    email = normalize_email(email)
    with transaction.atomic():
        candidate = Candidate.objects.select_for_update().filter(email__iexact=email).first()
        if candidate is None:
            candidate, _ = Candidate.objects.get_or_create(
                email=email,
                defaults={
                    "full_name": full_name.strip() or email.split("@")[0],
                    "email_canonical": canonical_email(email),
                },
            )
        if candidate.user_id is None:
            user = get_user_model()(username=f"candidate-{candidate.id.hex}", email=candidate.email)
            user.set_unusable_password()
            user.save()
            candidate.user = user
        if not candidate.email_canonical:
            candidate.email_canonical = canonical_email(candidate.email)
        if candidate.email_verified_at is None:
            candidate.email_verified_at = timezone.now()
        candidate.save(update_fields=["user", "email_canonical", "email_verified_at"])
    return candidate


def issue_tokens(candidate: Candidate, method: str) -> dict:
    """JWT pair for a candidate. `method` ("otp" or "password") is recorded as the `amr` claim."""
    refresh = RefreshToken.for_user(candidate.user)
    refresh["role"] = "candidate"
    refresh["amr"] = method
    return {"access": str(refresh.access_token), "refresh": str(refresh)}


def candidate_for(user):
    return Candidate.objects.filter(user=user).first() if user and user.is_authenticated else None


class IsCandidate(BasePermission):
    message = "Sign in as a candidate to continue."

    def has_permission(self, request, view):
        return candidate_for(request.user) is not None
