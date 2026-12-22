"""Serializers for auth profiles, technician profiles, notifications, and push tokens."""

from rest_framework import serializers
from core.models import DevicePushToken, Notification, TechnicianProfile, UserProfile, UserRole


class TechnicianProfileSerializer(serializers.ModelSerializer):
    class Meta:
        model = TechnicianProfile
        fields = [
            "id",
            "verification_status",
            "experience_years",
            "skills",
            "service_area",
            "bio",
            "certification_id",
            "rating",
            "completed_jobs_count",
            "is_available",
            "distance_km",
            "verified_at",
        ]
        read_only_fields = [
            "id",
            "verification_status",
            "rating",
            "completed_jobs_count",
            "verified_at",
        ]


class UserProfileSerializer(serializers.ModelSerializer):
    email = serializers.EmailField(source="user.email", read_only=True)
    technician_profile = TechnicianProfileSerializer(read_only=True)

    class Meta:
        model = UserProfile
        fields = [
            "id",
            "email",
            "supabase_uid",
            "full_name",
            "phone",
            "city",
            "state",
            "avatar_url",
            "role",
            "onboarding_completed",
            "technician_profile",
            "created_at",
            "updated_at",
        ]
        read_only_fields = ["id", "email", "supabase_uid", "role", "created_at", "updated_at"]


class OnboardingSerializer(serializers.Serializer):
    full_name = serializers.CharField(max_length=150)
    phone = serializers.CharField(max_length=30, required=False, allow_blank=True)
    city = serializers.CharField(max_length=100, required=False, default="Pune")
    state = serializers.CharField(max_length=100, required=False, default="Maharashtra")
    role = serializers.ChoiceField(choices=UserRole.choices, required=False)
    experience_years = serializers.IntegerField(min_value=0, max_value=60, required=False)
    skills = serializers.ListField(
        child=serializers.CharField(max_length=80), required=False
    )
    service_area = serializers.CharField(max_length=150, required=False, allow_blank=True)
    bio = serializers.CharField(max_length=1000, required=False, allow_blank=True)
    certification_id = serializers.CharField(max_length=100, required=False, allow_blank=True)


class AccountRegisterSerializer(serializers.Serializer):
    """Validated payload for creating a customer or technician account."""

    email = serializers.EmailField()
    password = serializers.CharField(min_length=6, write_only=True)
    full_name = serializers.CharField(max_length=150)
    role = serializers.ChoiceField(choices=UserRole.choices, default=UserRole.CUSTOMER)
    city = serializers.CharField(max_length=100, required=False, default="Pune")
    state = serializers.CharField(max_length=100, required=False, default="Maharashtra")
    phone = serializers.CharField(max_length=30, required=False, allow_blank=True)
    experience_years = serializers.IntegerField(min_value=0, max_value=60, required=False, default=2)
    skills = serializers.ListField(child=serializers.CharField(max_length=80), required=False)
    service_area = serializers.CharField(max_length=150, required=False, allow_blank=True)


DevAuthRegisterSerializer = AccountRegisterSerializer


class DevAuthLoginSerializer(serializers.Serializer):
    email = serializers.EmailField()
    password = serializers.CharField(write_only=True)


class DevicePushTokenSerializer(serializers.ModelSerializer):
    class Meta:
        model = DevicePushToken
        fields = ["id", "expo_push_token", "platform", "is_active", "updated_at"]
        read_only_fields = ["id", "updated_at"]


class NotificationSerializer(serializers.ModelSerializer):
    class Meta:
        model = Notification
        fields = [
            "id",
            "title",
            "body",
            "event_type",
            "reference_id",
            "is_read",
            "created_at",
        ]
        read_only_fields = ["id", "title", "body", "event_type", "reference_id", "created_at"]
