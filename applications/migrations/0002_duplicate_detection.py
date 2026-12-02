import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("applications", "0001_initial"),
        ("candidates", "0002_candidate_accounts_and_email_otp"),
    ]

    operations = [
        migrations.AddField(
            model_name="application",
            name="resume_hash",
            field=models.CharField(blank=True, max_length=64, null=True),
        ),
        migrations.AddField(
            model_name="application",
            name="text_hash",
            field=models.CharField(blank=True, db_index=True, max_length=64, null=True),
        ),
        migrations.AddField(
            model_name="application",
            name="duplicate_of",
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.SET_NULL,
                related_name="+",
                to="applications.application",
            ),
        ),
        migrations.AlterField(
            model_name="application",
            name="status",
            field=models.CharField(
                choices=[
                    ("PENDING", "Pending"),
                    ("SCREENING", "Screening"),
                    ("SHORTLISTED", "Shortlisted"),
                    ("REJECTED", "Rejected"),
                    ("INTERVIEW_IN_PROGRESS", "Interview In Progress"),
                    ("COMPLETED", "Completed"),
                    ("DUPLICATE", "Duplicate"),
                ],
                default="PENDING",
                max_length=30,
            ),
        ),
        # Fails if the table already has two applications from one candidate to one role;
        # there are none in the current local database.
        migrations.AddConstraint(
            model_name="application",
            constraint=models.UniqueConstraint(
                fields=("candidate", "job_position"), name="uniq_application_candidate_job"
            ),
        ),
        migrations.AddConstraint(
            model_name="application",
            constraint=models.UniqueConstraint(
                condition=models.Q(resume_hash__isnull=False),
                fields=("job_position", "resume_hash"),
                name="uniq_application_job_resume_hash",
            ),
        ),
    ]
