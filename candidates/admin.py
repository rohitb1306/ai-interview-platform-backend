from django.contrib import admin

from .models import Candidate


@admin.register(Candidate)
class CandidateAdmin(admin.ModelAdmin):
    list_display = ("full_name", "email", "email_verified_at", "has_account", "created_at")
    search_fields = ("full_name", "email", "email_canonical")
    readonly_fields = ("user", "email_canonical", "email_verified_at")

    @admin.display(boolean=True, description="Account")
    def has_account(self, candidate):
        return candidate.user_id is not None
