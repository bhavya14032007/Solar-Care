"""Serializers for marketplace services, verified technicians, bookings, photos, and checklists."""

from rest_framework import serializers
from core.models import TechnicianProfile, VerificationStatus
from marketplace.models import Booking, BookingEvent, BookingPhoto, MaintenanceService
from solar.serializers import SolarInstallationSerializer


class MaintenanceServiceSerializer(serializers.ModelSerializer):
    class Meta:
        model = MaintenanceService
        fields = [
            "id",
            "slug",
            "title",
            "category",
            "description",
            "price_inr",
            "estimated_duration_mins",
            "whats_included",
            "is_featured",
            "is_active",
        ]


class PublicTechnicianSerializer(serializers.ModelSerializer):
    full_name = serializers.CharField(source="profile.full_name", read_only=True)
    city = serializers.CharField(source="profile.city", read_only=True)
    state = serializers.CharField(source="profile.state", read_only=True)
    avatar_url = serializers.URLField(source="profile.avatar_url", read_only=True)

    class Meta:
        model = TechnicianProfile
        fields = [
            "id",
            "full_name",
            "city",
            "state",
            "avatar_url",
            "verification_status",
            "experience_years",
            "skills",
            "service_area",
            "bio",
            "rating",
            "completed_jobs_count",
            "is_available",
            "distance_km",
        ]


class BookingPhotoSerializer(serializers.ModelSerializer):
    class Meta:
        model = BookingPhoto
        fields = ["id", "photo_type", "image_url", "caption", "created_at"]


class BookingEventSerializer(serializers.ModelSerializer):
    actor_name = serializers.CharField(source="actor.full_name", read_only=True, default="")

    class Meta:
        model = BookingEvent
        fields = ["id", "status", "note", "actor_name", "created_at"]


class BookingSerializer(serializers.ModelSerializer):
    service_title = serializers.CharField(source="service.title", read_only=True)
    service_category = serializers.CharField(source="service.category", read_only=True)
    installation_name = serializers.CharField(source="installation.name", read_only=True)
    installation_summary = SolarInstallationSerializer(source="installation", read_only=True)
    customer_name = serializers.CharField(source="customer.full_name", read_only=True)
    customer_phone = serializers.CharField(source="customer.phone", read_only=True)
    technician_summary = PublicTechnicianSerializer(source="technician", read_only=True)
    photos = BookingPhotoSerializer(many=True, read_only=True)
    events = BookingEventSerializer(many=True, read_only=True)

    class Meta:
        model = Booking
        fields = [
            "id",
            "reference_code",
            "customer",
            "customer_name",
            "customer_phone",
            "installation",
            "installation_name",
            "installation_summary",
            "service",
            "service_title",
            "service_category",
            "technician",
            "technician_summary",
            "scheduled_date",
            "time_slot",
            "problem_description",
            "status",
            "service_address",
            "quoted_price_inr",
            "checklist_data",
            "technician_observations",
            "recommendations",
            "customer_confirmed",
            "started_at",
            "completed_at",
            "photos",
            "events",
            "created_at",
            "updated_at",
        ]
        read_only_fields = [
            "id",
            "reference_code",
            "customer",
            "status",
            "quoted_price_inr",
            "started_at",
            "completed_at",
            "created_at",
            "updated_at",
        ]


class CreateBookingSerializer(serializers.Serializer):
    installation_id = serializers.IntegerField()
    service_id = serializers.IntegerField()
    technician_id = serializers.IntegerField(required=False, allow_null=True)
    scheduled_date = serializers.DateField()
    time_slot = serializers.CharField(max_length=40)
    problem_description = serializers.CharField(max_length=1000, required=False, allow_blank=True)

    def validate_technician_id(self, value):
        if value is None:
            return None
        tech = TechnicianProfile.objects.filter(
            pk=value,
            verification_status=VerificationStatus.VERIFIED,
            is_available=True,
        ).first()
        if not tech:
            raise serializers.ValidationError(
                "Selected technician is not verified or unavailable."
            )
        return value


class CompleteBookingSerializer(serializers.Serializer):
    checklist_data = serializers.ListField(child=serializers.DictField(), required=False)
    technician_observations = serializers.CharField(max_length=2000)
    recommendations = serializers.CharField(max_length=2000, required=False, allow_blank=True)
