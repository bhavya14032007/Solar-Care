"""Serializers for solar installations, health scores, visual inspections, and AI assistant."""

from rest_framework import serializers
from solar.models import (
    AssistantConversation,
    AssistantMessage,
    HealthScoreSnapshot,
    SolarInstallation,
    VisualInspection,
)


class SolarInstallationSerializer(serializers.ModelSerializer):
    class Meta:
        model = SolarInstallation
        fields = [
            "id",
            "name",
            "installation_type",
            "address",
            "city",
            "state",
            "latitude",
            "longitude",
            "capacity_kw",
            "installation_date",
            "panel_manufacturer",
            "panel_model",
            "inverter_manufacturer",
            "inverter_model",
            "panel_count",
            "is_active",
            "created_at",
            "updated_at",
        ]
        read_only_fields = ["id", "created_at", "updated_at"]


class HealthScoreSnapshotSerializer(serializers.ModelSerializer):
    class Meta:
        model = HealthScoreSnapshot
        fields = [
            "id",
            "installation",
            "score",
            "category",
            "summary",
            "parameters",
            "factors",
            "recommendations",
            "is_simulated",
            "calculated_at",
        ]


class VisualInspectionSerializer(serializers.ModelSerializer):
    class Meta:
        model = VisualInspection
        fields = [
            "id",
            "installation",
            "image_url",
            "summary",
            "detected_issues",
            "overall_severity",
            "confidence",
            "recommended_action",
            "professional_inspection_recommended",
            "disclaimer",
            "ai_provider",
            "created_at",
        ]


class AssistantMessageSerializer(serializers.ModelSerializer):
    class Meta:
        model = AssistantMessage
        fields = ["id", "role", "content", "metadata", "created_at"]


class AssistantConversationSerializer(serializers.ModelSerializer):
    messages = AssistantMessageSerializer(many=True, read_only=True)

    class Meta:
        model = AssistantConversation
        fields = ["id", "installation", "title", "created_at", "updated_at", "messages"]


class AssistantChatInputSerializer(serializers.Serializer):
    message = serializers.CharField(max_length=2000)
    installation_id = serializers.IntegerField(required=False, allow_null=True)
    conversation_id = serializers.IntegerField(required=False, allow_null=True)
