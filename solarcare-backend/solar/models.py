"""Models for solar installations, generation telemetry, health scores, AI inspections, and AI assistant."""

from django.conf import settings
from django.db import models
from core.models import UserProfile


class InstallationType(models.TextChoices):
    RESIDENTIAL = "RESIDENTIAL", "Residential"
    COMMERCIAL = "COMMERCIAL", "Commercial"


class SolarInstallation(models.Model):
    owner = models.ForeignKey(
        UserProfile,
        on_delete=models.CASCADE,
        related_name="installations",
    )
    name = models.CharField(max_length=150)
    installation_type = models.CharField(
        max_length=20,
        choices=InstallationType.choices,
        default=InstallationType.RESIDENTIAL,
    )
    address = models.CharField(max_length=255)
    city = models.CharField(max_length=100, default="Pune")
    state = models.CharField(max_length=100, default="Maharashtra")
    latitude = models.DecimalField(max_digits=9, decimal_places=6, null=True, blank=True)
    longitude = models.DecimalField(max_digits=9, decimal_places=6, null=True, blank=True)
    capacity_kw = models.DecimalField(max_digits=7, decimal_places=2)
    installation_date = models.DateField()
    panel_manufacturer = models.CharField(max_length=120)
    panel_model = models.CharField(max_length=120)
    inverter_manufacturer = models.CharField(max_length=120)
    inverter_model = models.CharField(max_length=120)
    panel_count = models.PositiveIntegerField(default=1)
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-is_active", "-created_at"]

    def __str__(self) -> str:
        return f"{self.name} ({self.capacity_kw} kWp)"


class GenerationReading(models.Model):
    """Daily solar generation telemetry (explicitly flags simulated vs inverter-measured values)."""

    installation = models.ForeignKey(
        SolarInstallation,
        on_delete=models.CASCADE,
        related_name="readings",
    )
    date = models.DateField()
    actual_kwh = models.DecimalField(max_digits=8, decimal_places=2)
    expected_kwh = models.DecimalField(max_digits=8, decimal_places=2)
    irradiance_kwh_m2 = models.DecimalField(max_digits=5, decimal_places=2, default=5.6)
    ambient_temp_c = models.DecimalField(max_digits=4, decimal_places=1, default=28.0)
    is_simulated = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["date"]
        unique_together = ("installation", "date")


class HealthScoreSnapshot(models.Model):
    """Backend-authoritative Solar Health Score (0-100) and contributing factors."""

    installation = models.ForeignKey(
        SolarInstallation,
        on_delete=models.CASCADE,
        related_name="health_snapshots",
    )
    score = models.PositiveIntegerField()
    category = models.CharField(max_length=20)  # HEALTHY, ATTENTION, CRITICAL
    summary = models.TextField()
    parameters = models.JSONField(default=list)
    factors = models.JSONField(default=list)
    recommendations = models.JSONField(default=list)
    is_simulated = models.BooleanField(default=True)
    calculated_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-calculated_at"]


class VisualInspection(models.Model):
    """AI computer-vision visual inspection report for uploaded panel photographs."""

    installation = models.ForeignKey(
        SolarInstallation,
        on_delete=models.CASCADE,
        related_name="visual_inspections",
    )
    requested_by = models.ForeignKey(
        UserProfile,
        on_delete=models.CASCADE,
        related_name="visual_inspections",
    )
    image_url = models.URLField(max_length=600)
    summary = models.TextField()
    detected_issues = models.JSONField(default=list)
    overall_severity = models.CharField(max_length=20, default="LOW")
    confidence = models.FloatField(default=0.82)
    recommended_action = models.TextField()
    professional_inspection_recommended = models.BooleanField(default=False)
    disclaimer = models.TextField()
    ai_provider = models.CharField(max_length=40, default="gemini")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]


class AssistantConversation(models.Model):
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="ai_conversations",
    )
    installation = models.ForeignKey(
        SolarInstallation,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="ai_conversations",
    )
    title = models.CharField(max_length=160, default="SolarCare AI Chat")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-updated_at"]


class AssistantMessage(models.Model):
    conversation = models.ForeignKey(
        AssistantConversation,
        on_delete=models.CASCADE,
        related_name="messages",
    )
    role = models.CharField(max_length=20)  # user | assistant
    content = models.TextField()
    metadata = models.JSONField(default=dict, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["created_at"]
