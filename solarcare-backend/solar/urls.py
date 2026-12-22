"""URL routes for solar installations, dashboard, analytics, health score, inspections, and AI assistant."""

from django.urls import path
from solar.views import (
    AssistantConversationsView,
    CustomerDashboardView,
    InstallationDetailView,
    InstallationListCreateView,
    InstallationSelectActiveView,
    SolarAnalyticsView,
    SolarHealthView,
    VisualInspectionListCreateView,
)

urlpatterns = [
    path("dashboard/", CustomerDashboardView.as_view(), name="customer-dashboard"),
    path("installations/", InstallationListCreateView.as_view(), name="installation-list"),
    path("installations/<int:pk>/", InstallationDetailView.as_view(), name="installation-detail"),
    path("installations/<int:pk>/select/", InstallationSelectActiveView.as_view(), name="installation-select"),
    path("analytics/", SolarAnalyticsView.as_view(), name="solar-analytics"),
    path("health-score/", SolarHealthView.as_view(), name="solar-health"),
    path("diagnostics/inspections/", VisualInspectionListCreateView.as_view(), name="visual-inspections"),
    path("assistant/chat/", AssistantConversationsView.as_view(), name="assistant-chat"),
]
