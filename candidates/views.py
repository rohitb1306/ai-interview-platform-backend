from django.contrib.auth import get_user_model, password_validation
from django.core.exceptions import ValidationError
from rest_framework import status
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.throttling import ScopedRateThrottle
from rest_framework.views import APIView

from .accounts import (
    IsCandidate,
    candidate_for,
    find_candidate,
    get_or_create_verified_candidate,
    issue_tokens,
)
from .emails import normalize_email
from .otp import OTP_RESEND_COOLDOWN, OTPRateLimited, issue_otp, send_otp_email, verify_otp
from .serializers import (
    CandidateMeSerializer,
    CandidateProfileSerializer,
    EmailSerializer,
    PasswordLoginSerializer,
    SetPasswordSerializer,
    VerifyOTPSerializer,
)


class _PublicAuthView(APIView):
    # No authentication: a stale token in the header must not block signing in.
    authentication_classes = []
    permission_classes = [AllowAny]
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "candidate_auth"


def _auth_response(candidate, method):
    return Response(
        {**issue_tokens(candidate, method), "candidate": CandidateProfileSerializer(candidate).data}
    )


class RequestOTPView(_PublicAuthView):
    """Email a 6-digit code. Used both to register and to sign in."""

    def post(self, request):
        serializer = EmailSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        email = normalize_email(serializer.validated_data["email"])
        try:
            code = issue_otp(email)
        except OTPRateLimited as exc:
            return Response(
                {
                    "detail": f"Please wait {exc.retry_after_seconds}s before requesting another code.",
                    "retry_after": exc.retry_after_seconds,
                },
                status=status.HTTP_429_TOO_MANY_REQUESTS,
            )
        send_otp_email(email, code)
        return Response(
            {
                "detail": "We've emailed you a 6-digit code.",
                "resend_after": int(OTP_RESEND_COOLDOWN.total_seconds()),
            },
            status=status.HTTP_202_ACCEPTED,
        )


class VerifyOTPView(_PublicAuthView):
    """Check the emailed code; creates the account on first use, then signs in."""

    def post(self, request):
        serializer = VerifyOTPSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        email = normalize_email(data["email"])
        if not verify_otp(email, data["code"]):
            return Response(
                {"detail": "That code is invalid or has expired."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        candidate = get_or_create_verified_candidate(email, data.get("full_name", ""))
        return _auth_response(candidate, "otp")


class PasswordLoginView(_PublicAuthView):
    def post(self, request):
        serializer = PasswordLoginSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        candidate = find_candidate(data["email"])
        user = candidate.user if candidate else None
        if user is None:
            # Same hashing cost as a real check, so response time doesn't reveal accounts.
            get_user_model()().set_password(data["password"])
        if user is None or not user.is_active or not user.check_password(data["password"]):
            return Response(
                {"detail": "Incorrect email or password."},
                status=status.HTTP_401_UNAUTHORIZED,
            )
        return _auth_response(candidate, "password")


class CandidateMeView(APIView):
    permission_classes = [IsCandidate]

    def get(self, request):
        return Response(CandidateMeSerializer(candidate_for(request.user)).data)


class SetPasswordView(APIView):
    """Set a password, or change it.

    Changing needs the current password, unless this session was opened with an
    emailed code (that is how a forgotten password is reset).
    """

    permission_classes = [IsCandidate]

    def post(self, request):
        serializer = SetPasswordSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        user = request.user

        signed_in_with_code = request.auth is not None and request.auth.get("amr") == "otp"
        if user.has_usable_password() and not signed_in_with_code:
            if not user.check_password(data.get("current_password", "")):
                return Response(
                    {"current_password": ["Current password is incorrect."]},
                    status=status.HTTP_400_BAD_REQUEST,
                )
        try:
            password_validation.validate_password(data["password"], user)
        except ValidationError as exc:
            return Response({"password": exc.messages}, status=status.HTTP_400_BAD_REQUEST)

        user.set_password(data["password"])
        user.save(update_fields=["password"])
        return Response(CandidateProfileSerializer(candidate_for(user)).data)
