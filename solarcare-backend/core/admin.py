"""Django admin configuration for core profiles and technician verification."""

from django.contrib import admin
from django.utils import timezone
from core.models import DevicePushToken, Notification, TechnicianProfile, UserProfile, VerificationStatus


@admin.register(UserProfile)
class UserProfileAdmin(admin.ModelAdmin):
    list_display = ("id", "full_name", "user", "role", "city", "onboarding_completed")
    list_filter = ("role", "onboarding_completed")
    search_fields = ("full_name", "user__email", "supabase_uid")


@admin.register(TechnicianProfile)
class TechnicianProfileAdmin(admin.ModelAdmin):
    list_display = ("id", "profile", "verification_status", "experience_years", "service_area", "rating", "completed_jobs_count")
    list_filter = ("verification_status", "is_available")
    actions = ["verify_technicians", "reject_technicians"]

    @admin.action(description="Mark selected technicians as VERIFIED")
    def verify_technicians(self, request, queryset):
        queryset.update(verification_status=VerificationStatus.VERIFIED, verified_at=timezone.now())

    @admin.action(description="Mark selected technicians as REJECTED")
    def reject_technicians(self, request, queryset):
        queryset.update(verification_status=VerificationStatus.REJECTED)


admin.site.register(DevicePushToken)
admin.site.register(Notification)
