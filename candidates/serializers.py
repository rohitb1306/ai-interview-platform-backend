from rest_framework import serializers

from applications.models import Application, ApplicationStatus

from .models import Candidate


class EmailSerializer(serializers.Serializer):
    email = serializers.EmailField(max_length=150)


class VerifyOTPSerializer(EmailSerializer):
    code = serializers.RegexField(r"^\d{6}$", error_messages={"invalid": "Enter the 6-digit code."})
    full_name = serializers.CharField(max_length=100, required=False, allow_blank=True)


class PasswordLoginSerializer(EmailSerializer):
    password = serializers.CharField(trim_whitespace=False)


class SetPasswordSerializer(serializers.Serializer):
    password = serializers.CharField(trim_whitespace=False)
    current_password = serializers.CharField(trim_whitespace=False, required=False)


class CandidateProfileSerializer(serializers.ModelSerializer):
    has_password = serializers.SerializerMethodField()

    class Meta:
        model = Candidate
        fields = ["id", "full_name", "email", "has_password"]

    def get_has_password(self, candidate):
        return bool(candidate.user and candidate.user.has_usable_password())


# Statuses a candidate sees. Duplicate flags are an internal review signal.
CANDIDATE_VISIBLE_STATUS = {ApplicationStatus.DUPLICATE: ApplicationStatus.SCREENING}


class CandidateApplicationSerializer(serializers.ModelSerializer):
    job_id = serializers.UUIDField(source="job_position.id")
    job_title = serializers.CharField(source="job_position.title")
    status = serializers.SerializerMethodField()

    class Meta:
        model = Application
        fields = ["id", "job_id", "job_title", "status", "created_at"]

    def get_status(self, application):
        return CANDIDATE_VISIBLE_STATUS.get(application.status, application.status)


class CandidateMeSerializer(CandidateProfileSerializer):
    applications = serializers.SerializerMethodField()

    class Meta(CandidateProfileSerializer.Meta):
        fields = CandidateProfileSerializer.Meta.fields + ["applications"]

    def get_applications(self, candidate):
        qs = candidate.applications.select_related("job_position").order_by("-created_at")
        return CandidateApplicationSerializer(qs, many=True).data
