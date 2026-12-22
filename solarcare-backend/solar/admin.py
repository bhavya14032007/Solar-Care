"""Django admin registration for solar models."""

from django.contrib import admin
from solar.models import (
    AssistantConversation,
    AssistantMessage,
    GenerationReading,
    HealthScoreSnapshot,
    SolarInstallation,
    VisualInspection,
)

admin.site.register(SolarInstallation)
admin.site.register(GenerationReading)
admin.site.register(HealthScoreSnapshot)
admin.site.register(VisualInspection)
admin.site.register(AssistantConversation)
admin.site.register(AssistantMessage)
