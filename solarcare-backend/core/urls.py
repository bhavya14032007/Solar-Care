"""URL routes for core auth, profiles, notifications, and health check."""

from django.urls import path
from core.views import (
    AccountRegisterView,
    DevLoginView,
    DevRegisterView,
    DevicePushTokenView,
    HealthCheckView,
    MeProfileView,
    NotificationListView,
    NotificationReadView,
    OnboardingView,
    RootStatusView,
    TechnicianProfileMeView,
)

urlpatterns = [
    path("", RootStatusView.as_view(), name="api-v1-root"),
    path("health/", HealthCheckView.as_view(), name="health-check"),
    path("auth/me/", MeProfileView.as_view(), name="auth-me"),
    path("auth/register/", AccountRegisterView.as_view(), name="auth-register"),
    path("auth/onboarding/", OnboardingView.as_view(), name="auth-onboarding"),
    path("auth/technician-profile/", TechnicianProfileMeView.as_view(), name="auth-tech-profile"),
    path("auth/dev/register/", DevRegisterView.as_view(), name="auth-dev-register"),
    path("auth/dev/login/", DevLoginView.as_view(), name="auth-dev-login"),
    path("notifications/", NotificationListView.as_view(), name="notification-list"),
    path("notifications/read-all/", NotificationReadView.as_view(), name="notification-read-all"),
    path("notifications/<int:pk>/read/", NotificationReadView.as_view(), name="notification-read"),
    path("notifications/push-token/", DevicePushTokenView.as_view(), name="push-token"),
]
