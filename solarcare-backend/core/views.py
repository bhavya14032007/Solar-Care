"""Views for authentication, profiles, technician onboarding, notifications, and health check."""

from datetime import datetime, timedelta, timezone
import uuid
import jwt
from django.conf import settings
from django.contrib.auth import authenticate, get_user_model
from django.db import transaction
from django.http import JsonResponse
from django.shortcuts import render
from django.views import View
from rest_framework import generics, permissions, status
from rest_framework.response import Response
from rest_framework.views import APIView

from core.models import (
    DevicePushToken,
    Notification,
    TechnicianProfile,
    UserProfile,
    UserRole,
)
from core.authentication import is_local_dev_auth_enabled
from core.permissions import IsTechnician
from solar.services.gemini_service import get_gemini_api_keys
from core.serializers import (
    DevAuthLoginSerializer,
    DevAuthRegisterSerializer,
    DevicePushTokenSerializer,
    NotificationSerializer,
    OnboardingSerializer,
    TechnicianProfileSerializer,
    UserProfileSerializer,
)

User = get_user_model()


def _issue_local_dev_jwt(profile: UserProfile) -> str:
    """Issue a signed HS256 JWT only when Supabase credentials are not configured in DEBUG mode."""
    now = datetime.now(tz=timezone.utc)
    payload = {
        "iss": "solarcare-local-dev",
        "aud": "solarcare-mobile",
        "sub": profile.supabase_uid or str(profile.user_id),
        "email": profile.user.email,
        "iat": int(now.timestamp()),
        "exp": int((now + timedelta(days=7)).timestamp()),
    }
    return jwt.encode(payload, settings.SECRET_KEY, algorithm="HS256")


def _get_backend_status_summary() -> dict:
    """Return safe runtime capability flags without exposing credentials or secrets."""
    supabase_configured = bool(
        settings.SUPABASE_URL and (settings.SUPABASE_JWT_SECRET or settings.SUPABASE_ANON_KEY)
    )
    db_engine = settings.DATABASES.get("default", {}).get("ENGINE", "")
    gemini_keys = get_gemini_api_keys()
    return {
        "status": "ok",
        "service": "solarcare-backend",
        "supabase_auth_configured": supabase_configured,
        "local_dev_auth_enabled": is_local_dev_auth_enabled(),
        "gemini_configured": len(gemini_keys) > 0,
        "gemini_key_pool_size": len(gemini_keys),
        "database_engine": "PostgreSQL" if "postgresql" in db_engine else "SQLite (Local Dev)",
    }


class RootStatusView(View):
    """Serve an informative status page for browsers and JSON index for API clients at `/`."""

    ENDPOINT_CATALOG = [
        {"name": "health", "path": "/api/v1/health/", "description": "Public service readiness & capability flags", "public": True},
        {"name": "auth_me", "path": "/api/v1/auth/me/", "description": "Authenticated user profile and authoritative role", "public": False},
        {"name": "dashboard", "path": "/api/v1/dashboard/", "description": "Customer energy KPIs, active array, alerts & bookings", "public": False},
        {"name": "installations", "path": "/api/v1/installations/", "description": "Solar array registration and active system switching", "public": False},
        {"name": "diagnostics", "path": "/api/v1/diagnostics/inspections/", "description": "AI visual panel inspection & assistant chat", "public": False},
        {"name": "services", "path": "/api/v1/services/", "description": "Solar cleaning, inspection & O&M service catalog", "public": True},
        {"name": "bookings", "path": "/api/v1/bookings/", "description": "Maintenance booking creation, tracking & passport", "public": False},
        {"name": "technician_dashboard", "path": "/api/v1/technician/dashboard/", "description": "Verified technician job queue, checklist & uploads", "public": False},
        {"name": "admin", "path": "/admin/", "description": "Django administration panel", "public": True},
    ]

    def get(self, request):
        summary = _get_backend_status_summary()
        accept = request.META.get("HTTP_ACCEPT", "")
        if request.GET.get("format") == "json" or "text/html" not in accept:
            return JsonResponse(
                {
                    **summary,
                    "api_base": "/api/v1/",
                    "endpoints": {item["name"]: item["path"] for item in self.ENDPOINT_CATALOG},
                }
            )
        return render(
            request,
            "core/api_root.html",
            {**summary, "endpoints": self.ENDPOINT_CATALOG},
        )


class HealthCheckView(APIView):
    """Public health check reporting backend readiness and auth mode."""

    permission_classes = [permissions.AllowAny]
    authentication_classes = []

    def get(self, request):
        summary = _get_backend_status_summary()
        return Response(
            {
                "status": summary["status"],
                "service": summary["service"],
                "supabase_auth_configured": summary["supabase_auth_configured"],
                "local_dev_auth_enabled": summary["local_dev_auth_enabled"],
                "gemini_configured": summary["gemini_configured"],
                "gemini_key_pool_size": summary["gemini_key_pool_size"],
            }
        )


class MeProfileView(APIView):
    """Retrieve or update the authenticated user's profile."""

    def get(self, request):
        profile = request.user.profile
        return Response(UserProfileSerializer(profile).data)

    def patch(self, request):
        profile = request.user.profile
        serializer = UserProfileSerializer(profile, data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        serializer.save()
        return Response(serializer.data)


class OnboardingView(APIView):
    """Complete initial profile setup and technician metadata (never auto-verifies technicians)."""

    @transaction.atomic
    def post(self, request):
        profile = request.user.profile
        serializer = OnboardingSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data

        was_completed = profile.onboarding_completed
        profile.full_name = data["full_name"]
        profile.phone = data.get("phone", profile.phone)
        profile.city = data.get("city", profile.city)
        profile.state = data.get("state", profile.state)
        profile.onboarding_completed = True

        # Allow setting initial role ONLY if onboarding was not yet completed
        requested_role = data.get("role")
        if requested_role and not was_completed:
            profile.role = requested_role

        profile.save()

        if profile.role == UserRole.TECHNICIAN:
            tech, _ = TechnicianProfile.objects.get_or_create(profile=profile)
            if "experience_years" in data:
                tech.experience_years = data["experience_years"]
            if "skills" in data:
                tech.skills = data["skills"]
            if "service_area" in data:
                tech.service_area = data["service_area"]
            if "bio" in data:
                tech.bio = data["bio"]
            if "certification_id" in data:
                tech.certification_id = data["certification_id"]
            tech.save()

        return Response(UserProfileSerializer(profile).data, status=status.HTTP_200_OK)


class TechnicianProfileMeView(APIView):
    """Update professional details for the authenticated technician."""

    permission_classes = [permissions.IsAuthenticated, IsTechnician]

    def get(self, request):
        tech, _ = TechnicianProfile.objects.get_or_create(profile=request.user.profile)
        return Response(TechnicianProfileSerializer(tech).data)

    def patch(self, request):
        tech, _ = TechnicianProfile.objects.get_or_create(profile=request.user.profile)
        serializer = TechnicianProfileSerializer(tech, data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        serializer.save()
        return Response(serializer.data)


class DevRegisterView(APIView):
    """Local development registration fallback when Supabase keys are not yet configured."""

    permission_classes = [permissions.AllowAny]
    authentication_classes = []

    @transaction.atomic
    def post(self, request):
        if not is_local_dev_auth_enabled():
            return Response(
                {"detail": "Local dev auth is disabled. Use Supabase Auth."},
                status=status.HTTP_403_FORBIDDEN,
            )
        serializer = DevAuthRegisterSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        email = data["email"].strip().lower()

        if User.objects.filter(email__iexact=email).exists():
            return Response(
                {"detail": "An account with this email already exists."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        uid = str(uuid.uuid4())
        user = User.objects.create_user(
            username=email,
            email=email,
            password=data["password"],
        )
        profile = UserProfile.objects.create(
            user=user,
            supabase_uid=uid,
            full_name=data["full_name"],
            phone=data.get("phone", ""),
            city=data.get("city", "Pune"),
            state=data.get("state", "Maharashtra"),
            role=data["role"],
            onboarding_completed=True,
        )
        if profile.role == UserRole.TECHNICIAN:
            TechnicianProfile.objects.create(
                profile=profile,
                experience_years=data.get("experience_years", 2),
                skills=data.get("skills", ["Panel Cleaning", "General Inspection"]),
                service_area=data.get("service_area") or f"{profile.city}, {profile.state}",
            )

        token = _issue_local_dev_jwt(profile)
        return Response(
            {
                "access_token": token,
                "token_type": "bearer",
                "auth_mode": "local_dev",
                "profile": UserProfileSerializer(profile).data,
            },
            status=status.HTTP_201_CREATED,
        )


class DevLoginView(APIView):
    """Local development login fallback when Supabase keys are not yet configured."""

    permission_classes = [permissions.AllowAny]
    authentication_classes = []

    def post(self, request):
        if not is_local_dev_auth_enabled():
            return Response(
                {"detail": "Local dev auth is disabled. Use Supabase Auth."},
                status=status.HTTP_403_FORBIDDEN,
            )
        serializer = DevAuthLoginSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        email = serializer.validated_data["email"].strip().lower()
        password = serializer.validated_data["password"]

        user_obj = User.objects.filter(email__iexact=email).first()
        user = authenticate(username=user_obj.username, password=password) if user_obj else None
        if not user:
            return Response(
                {"detail": "Invalid email or password."},
                status=status.HTTP_401_UNAUTHORIZED,
            )

        profile = user.profile
        token = _issue_local_dev_jwt(profile)
        return Response(
            {
                "access_token": token,
                "token_type": "bearer",
                "auth_mode": "local_dev",
                "profile": UserProfileSerializer(profile).data,
            }
        )


class DevicePushTokenView(APIView):
    """Register or deactivate an Expo push token for the authenticated user."""

    def post(self, request):
        serializer = DevicePushTokenSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        token_str = serializer.validated_data["expo_push_token"]
        platform = serializer.validated_data.get("platform", "android")
        obj, _ = DevicePushToken.objects.update_or_create(
            expo_push_token=token_str,
            defaults={"user": request.user, "platform": platform, "is_active": True},
        )
        return Response(DevicePushTokenSerializer(obj).data, status=status.HTTP_201_CREATED)


class NotificationListView(generics.ListAPIView):
    """List notifications for the authenticated user."""

    serializer_class = NotificationSerializer

    def get_queryset(self):
        return Notification.objects.filter(user=self.request.user)


class NotificationReadView(APIView):
    """Mark one or all notifications as read."""

    def post(self, request, pk=None):
        qs = Notification.objects.filter(user=request.user)
        if pk is not None:
            notif = qs.filter(pk=pk).first()
            if not notif:
                return Response({"detail": "Notification not found."}, status=status.HTTP_404_NOT_FOUND)
            notif.is_read = True
            notif.save(update_fields=["is_read"])
            return Response(NotificationSerializer(notif).data)

        updated = qs.filter(is_read=False).update(is_read=True)
        return Response({"marked_read": updated})
