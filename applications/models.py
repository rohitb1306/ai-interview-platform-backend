import uuid

from django.db import models


class ApplicationStatus(models.TextChoices):
    PENDING = "PENDING"
    SCREENING = "SCREENING"
    SHORTLISTED = "SHORTLISTED"
    REJECTED = "REJECTED"
    INTERVIEW_IN_PROGRESS = "INTERVIEW_IN_PROGRESS"
    COMPLETED = "COMPLETED"
    # Resume text matches an earlier application to the same role from another
    # account. Held for recruiter review instead of being auto-screened.
    DUPLICATE = "DUPLICATE"


class Application(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    candidate = models.ForeignKey(
        "candidates.Candidate", on_delete=models.CASCADE, related_name="applications"
    )
    job_position = models.ForeignKey(
        "jobs.JobPosition", on_delete=models.PROTECT, related_name="applications"
    )
    resume_file = models.FileField(upload_to="resumes/%Y/%m/")
    # SHA-256 of the uploaded file bytes (catches the exact same file).
    resume_hash = models.CharField(max_length=64, null=True, blank=True)
    # SHA-256 of the normalised extracted text (catches the same resume re-exported).
    text_hash = models.CharField(max_length=64, null=True, blank=True, db_index=True)
    duplicate_of = models.ForeignKey(
        "self", on_delete=models.SET_NULL, null=True, blank=True, related_name="+"
    )
    extracted_text = models.TextField(blank=True, null=True)
    match_score = models.DecimalField(max_digits=5, decimal_places=2, null=True)
    gap_analysis = models.JSONField(null=True, blank=True)
    status = models.CharField(
        max_length=30, choices=ApplicationStatus.choices, default=ApplicationStatus.PENDING
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["candidate", "job_position"], name="uniq_application_candidate_job"
            ),
            models.UniqueConstraint(
                fields=["job_position", "resume_hash"],
                condition=models.Q(resume_hash__isnull=False),
                name="uniq_application_job_resume_hash",
            ),
        ]

    def __str__(self):
        return f"{self.candidate.full_name} -> {self.job_position.title} ({self.status})"
