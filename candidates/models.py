import uuid

from django.conf import settings
from django.db import models


class Candidate(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    full_name = models.CharField(max_length=100)
    email = models.EmailField(max_length=150, unique=True)
    # Alias-free form of the email (no "+tag", Gmail dots removed), used to spot
    # the same inbox applying twice under different addresses.
    email_canonical = models.CharField(max_length=150, blank=True, db_index=True)
    # Login account; null for candidates who applied before accounts existed.
    user = models.OneToOneField(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="candidate",
    )
    email_verified_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f"{self.full_name} <{self.email}>"


class EmailOTP(models.Model):
    """A one-time 6-digit code emailed to prove ownership of an address."""

    email = models.EmailField(max_length=150, db_index=True)
    code_hash = models.CharField(max_length=64)
    expires_at = models.DateTimeField()
    attempts = models.PositiveSmallIntegerField(default=0)
    # Set when the code is used, or superseded by a newer code.
    consumed_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f"OTP for {self.email}"
