"""Models for maintenance services, bookings, checklists, before/after photos, and audit events."""

import uuid
from django.db import models
from core.models import TechnicianProfile, UserProfile
from solar.models import SolarInstallation


class ServiceCategory(models.TextChoices):
    CLEANING = "CLEANING", "Solar Panel Cleaning"
    GENERAL_INSPECTION = "GENERAL_INSPECTION", "General Solar Inspection"
    INVERTER_INSPECTION = "INVERTER_INSPECTION", "Inverter Inspection"
    PERFORMANCE_ASSESSMENT = "PERFORMANCE_ASSESSMENT", "Performance Assessment"
    PREVENTIVE_MAINTENANCE = "PREVENTIVE_MAINTENANCE", "Preventive Maintenance"


class BookingStatus(models.TextChoices):
    PENDING = "PENDING", "Pending"
    ACCEPTED = "ACCEPTED", "Accepted"
    IN_PROGRESS = "IN_PROGRESS", "In progress"
    COMPLETED = "COMPLETED", "Completed"
    REJECTED = "REJECTED", "Rejected"
    CANCELLED = "CANCELLED", "Cancelled"


class PhotoType(models.TextChoices):
    BEFORE = "BEFORE", "Before Service"
    AFTER = "AFTER", "After Service"
    DIAGNOSTIC = "DIAGNOSTIC", "Diagnostic"


DEFAULT_INSPECTION_CHECKLIST = [
    {"key": "visual_inspection", "label": "Visual inspection completed", "completed": False},
    {"key": "panel_surface", "label": "Panel surface checked", "completed": False},
    {"key": "visible_debris", "label": "Visible debris checked", "completed": False},
    {"key": "mounting_condition", "label": "Mounting condition inspected", "completed": False},
    {"key": "cable_visual", "label": "Cable condition visually checked where safe", "completed": False},
    {"key": "inverter_status", "label": "Inverter status recorded", "completed": False},
    {"key": "observations_recorded", "label": "Observations recorded", "completed": False},
    {"key": "photos_uploaded", "label": "Photographs uploaded", "completed": False},
]


class MaintenanceService(models.Model):
    slug = models.SlugField(unique=True)
    title = models.CharField(max_length=150)
    category = models.CharField(max_length=40, choices=ServiceCategory.choices)
    description = models.TextField()
    price_inr = models.DecimalField(max_digits=8, decimal_places=2)
    estimated_duration_mins = models.PositiveIntegerField(default=60)
    whats_included = models.JSONField(default=list)
    is_featured = models.BooleanField(default=False)
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ["-is_featured", "price_inr"]

    def __str__(self) -> str:
        return f"{self.title} (₹{self.price_inr})"


class Booking(models.Model):
    reference_code = models.CharField(max_length=24, unique=True, editable=False)
    customer = models.ForeignKey(
        UserProfile,
        on_delete=models.CASCADE,
        related_name="customer_bookings",
    )
    installation = models.ForeignKey(
        SolarInstallation,
        on_delete=models.CASCADE,
        related_name="bookings",
    )
    service = models.ForeignKey(
        MaintenanceService,
        on_delete=models.PROTECT,
        related_name="bookings",
    )
    technician = models.ForeignKey(
        TechnicianProfile,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="assigned_bookings",
    )
    scheduled_date = models.DateField()
    time_slot = models.CharField(max_length=40)
    problem_description = models.TextField(blank=True)
    status = models.CharField(
        max_length=20,
        choices=BookingStatus.choices,
        default=BookingStatus.PENDING,
    )
    service_address = models.CharField(max_length=255)
    quoted_price_inr = models.DecimalField(max_digits=8, decimal_places=2)
    checklist_data = models.JSONField(default=list, blank=True)
    technician_observations = models.TextField(blank=True)
    recommendations = models.TextField(blank=True)
    customer_confirmed = models.BooleanField(default=False)
    started_at = models.DateTimeField(null=True, blank=True)
    completed_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-created_at"]

    def save(self, *args, **kwargs):
        if not self.reference_code:
            self.reference_code = f"SC-{uuid.uuid4().hex[:6].upper()}"
        if not self.checklist_data:
            self.checklist_data = [dict(item) for item in DEFAULT_INSPECTION_CHECKLIST]
        super().save(*args, **kwargs)

    def __str__(self) -> str:
        return f"{self.reference_code} ({self.status})"


class BookingPhoto(models.Model):
    booking = models.ForeignKey(
        Booking,
        on_delete=models.CASCADE,
        related_name="photos",
    )
    uploaded_by = models.ForeignKey(
        UserProfile,
        on_delete=models.CASCADE,
        related_name="uploaded_booking_photos",
    )
    photo_type = models.CharField(max_length=20, choices=PhotoType.choices)
    image_url = models.URLField(max_length=600)
    caption = models.CharField(max_length=200, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["created_at"]


class BookingEvent(models.Model):
    booking = models.ForeignKey(
        Booking,
        on_delete=models.CASCADE,
        related_name="events",
    )
    actor = models.ForeignKey(
        UserProfile,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
    )
    status = models.CharField(max_length=20, choices=BookingStatus.choices)
    note = models.CharField(max_length=255, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["created_at"]
