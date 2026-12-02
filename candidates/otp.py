import hashlib
import hmac
import secrets
from datetime import timedelta

from django.conf import settings
from django.core.mail import send_mail
from django.db import transaction
from django.utils import timezone

from .models import EmailOTP

OTP_TTL = timedelta(minutes=10)
OTP_MAX_ATTEMPTS = 5
OTP_RESEND_COOLDOWN = timedelta(seconds=60)
OTP_MAX_PER_HOUR = 5


class OTPRateLimited(Exception):
    def __init__(self, retry_after_seconds: int):
        super().__init__("Too many codes requested.")
        self.retry_after_seconds = retry_after_seconds


def _hash_code(email: str, code: str) -> str:
    return hmac.new(
        settings.SECRET_KEY.encode(), f"{email}:{code}".encode(), hashlib.sha256
    ).hexdigest()


def issue_otp(email: str) -> str:
    """Create a fresh code for `email`, invalidating earlier ones. Returns the raw code."""
    now = timezone.now()
    recent = EmailOTP.objects.filter(email=email, created_at__gte=now - timedelta(hours=1))
    last = recent.order_by("-created_at").first()
    if last and now - last.created_at < OTP_RESEND_COOLDOWN:
        wait = OTP_RESEND_COOLDOWN - (now - last.created_at)
        raise OTPRateLimited(max(1, int(wait.total_seconds())))
    if recent.count() >= OTP_MAX_PER_HOUR:
        oldest = recent.order_by("created_at").first()
        wait = oldest.created_at + timedelta(hours=1) - now
        raise OTPRateLimited(max(1, int(wait.total_seconds())))

    code = f"{secrets.randbelow(10**6):06d}"
    with transaction.atomic():
        EmailOTP.objects.filter(email=email, consumed_at__isnull=True).update(consumed_at=now)
        EmailOTP.objects.create(
            email=email, code_hash=_hash_code(email, code), expires_at=now + OTP_TTL
        )
    return code


def verify_otp(email: str, code: str) -> bool:
    """Check and consume the latest code for `email`. Wrong guesses count toward a limit."""
    now = timezone.now()
    with transaction.atomic():
        otp = (
            EmailOTP.objects.select_for_update()
            .filter(email=email, consumed_at__isnull=True, expires_at__gt=now)
            .order_by("-created_at")
            .first()
        )
        if otp is None or otp.attempts >= OTP_MAX_ATTEMPTS:
            return False
        if not hmac.compare_digest(otp.code_hash, _hash_code(email, code)):
            otp.attempts += 1
            otp.save(update_fields=["attempts"])
            return False
        otp.consumed_at = now
        otp.save(update_fields=["consumed_at"])
        return True


def send_otp_email(email: str, code: str) -> None:
    minutes = int(OTP_TTL.total_seconds() // 60)
    send_mail(
        subject=f"Your verification code: {code}",
        message=(
            f"Your verification code is {code}.\n\n"
            f"It expires in {minutes} minutes. If you didn't request it, you can ignore this email."
        ),
        from_email=settings.DEFAULT_FROM_EMAIL,
        recipient_list=[email],
    )
