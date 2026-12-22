"""Views for solar installations, customer dashboard, analytics, health score, visual inspection, and AI assistant."""

from django.db import transaction
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework import generics, permissions, status
from rest_framework.parsers import FormParser, MultiPartParser
from rest_framework.response import Response
from rest_framework.views import APIView

from core.models import Notification
from core.permissions import IsCustomer
from core.storage import upload_validated_image
from solar.models import (
    AssistantConversation,
    AssistantMessage,
    HealthScoreSnapshot,
    SolarInstallation,
    VisualInspection,
)
from solar.serializers import (
    AssistantChatInputSerializer,
    AssistantConversationSerializer,
    AssistantMessageSerializer,
    HealthScoreSnapshotSerializer,
    SolarInstallationSerializer,
    VisualInspectionSerializer,
)
from solar.services.analytics_service import ensure_installation_telemetry, get_analytics_payload
from solar.services.gemini_service import analyze_panel_image, generate_assistant_reply
from solar.services.health_service import calculate_and_store_health_score


def _get_customer_installation(user, installation_id=None) -> SolarInstallation | None:
    qs = SolarInstallation.objects.filter(owner=user.profile)
    if installation_id:
        return get_object_or_404(qs, pk=installation_id)
    return qs.filter(is_active=True).first() or qs.first()


class InstallationListCreateView(generics.ListCreateAPIView):
    """List customer's solar installations or register a new installation."""

    serializer_class = SolarInstallationSerializer
    permission_classes = [permissions.IsAuthenticated, IsCustomer]

    def get_queryset(self):
        return SolarInstallation.objects.filter(owner=self.request.user.profile)

    @transaction.atomic
    def perform_create(self, serializer):
        profile = self.request.user.profile
        is_first = not SolarInstallation.objects.filter(owner=profile).exists()
        is_active = serializer.validated_data.get("is_active", True) or is_first
        if is_active:
            SolarInstallation.objects.filter(owner=profile, is_active=True).update(is_active=False)
        installation = serializer.save(owner=profile, is_active=is_active)
        ensure_installation_telemetry(installation)
        calculate_and_store_health_score(installation)


class InstallationDetailView(generics.RetrieveUpdateDestroyAPIView):
    """Retrieve, update, or remove a customer's solar installation."""

    serializer_class = SolarInstallationSerializer
    permission_classes = [permissions.IsAuthenticated, IsCustomer]

    def get_queryset(self):
        return SolarInstallation.objects.filter(owner=self.request.user.profile)

    @transaction.atomic
    def perform_update(self, serializer):
        instance = serializer.save()
        if instance.is_active:
            SolarInstallation.objects.filter(owner=self.request.user.profile).exclude(
                pk=instance.pk
            ).update(is_active=False)


class InstallationSelectActiveView(APIView):
    """Set an installation as the customer's active installation."""

    permission_classes = [permissions.IsAuthenticated, IsCustomer]

    @transaction.atomic
    def post(self, request, pk: int):
        inst = get_object_or_404(SolarInstallation, pk=pk, owner=request.user.profile)
        SolarInstallation.objects.filter(owner=request.user.profile).update(is_active=False)
        inst.is_active = True
        inst.save(update_fields=["is_active"])
        return Response(SolarInstallationSerializer(inst).data)


class CustomerDashboardView(APIView):
    """Aggregate backend data for the customer home dashboard."""

    permission_classes = [permissions.IsAuthenticated, IsCustomer]

    def get(self, request):
        profile = request.user.profile
        installation_id = request.query_params.get("installation_id")
        installation = _get_customer_installation(request.user, installation_id)

        from marketplace.models import Booking, BookingStatus
        from marketplace.serializers import BookingSerializer

        active_bookings_qs = Booking.objects.filter(
            customer=profile,
            status__in=[BookingStatus.PENDING, BookingStatus.ACCEPTED, BookingStatus.IN_PROGRESS],
        ).select_related("service", "installation", "technician__profile")[:5]

        recent_maintenance_qs = Booking.objects.filter(
            customer=profile,
            status=BookingStatus.COMPLETED,
        ).select_related("service", "installation", "technician__profile")[:3]

        unread_notifications = Notification.objects.filter(user=request.user, is_read=False)[:5]

        if not installation:
            return Response(
                {
                    "has_installation": False,
                    "active_installation": None,
                    "analytics": None,
                    "health": None,
                    "active_bookings": BookingSerializer(active_bookings_qs, many=True).data,
                    "recent_maintenance": BookingSerializer(recent_maintenance_qs, many=True).data,
                    "recent_alerts": [
                        {
                            "id": n.id,
                            "title": n.title,
                            "body": n.body,
                            "event_type": n.event_type,
                            "created_at": n.created_at,
                        }
                        for n in unread_notifications
                    ],
                    "ai_recommendation": "Add your solar installation to unlock real-time analytics, health scoring, and AI diagnostics.",
                    "last_synced_at": timezone.now().isoformat(),
                }
            )

        analytics = get_analytics_payload(installation, period="week")
        health = installation.health_snapshots.first() or calculate_and_store_health_score(installation)

        return Response(
            {
                "has_installation": True,
                "active_installation": SolarInstallationSerializer(installation).data,
                "analytics": analytics,
                "health": HealthScoreSnapshotSerializer(health).data,
                "active_bookings": BookingSerializer(active_bookings_qs, many=True).data,
                "recent_maintenance": BookingSerializer(recent_maintenance_qs, many=True).data,
                "recent_alerts": [
                    {
                        "id": n.id,
                        "title": n.title,
                        "body": n.body,
                        "event_type": n.event_type,
                        "created_at": n.created_at,
                    }
                    for n in unread_notifications
                ],
                "ai_recommendation": health.recommendations[0] if health.recommendations else health.summary,
                "last_synced_at": timezone.now().isoformat(),
            }
        )


class SolarAnalyticsView(APIView):
    """Return generation KPIs and time-series for day/week/month/year."""

    permission_classes = [permissions.IsAuthenticated, IsCustomer]

    def get(self, request):
        installation_id = request.query_params.get("installation_id")
        period = request.query_params.get("period", "month")
        installation = _get_customer_installation(request.user, installation_id)
        if not installation:
            return Response(
                {"detail": "No solar installation found. Please add an installation first."},
                status=status.HTTP_404_NOT_FOUND,
            )
        return Response(get_analytics_payload(installation, period=period))


class SolarHealthView(APIView):
    """Return latest backend-calculated Solar Health Score + history (or recalculate)."""

    permission_classes = [permissions.IsAuthenticated, IsCustomer]

    def get(self, request):
        installation_id = request.query_params.get("installation_id")
        installation = _get_customer_installation(request.user, installation_id)
        if not installation:
            return Response(
                {"detail": "No solar installation found."},
                status=status.HTTP_404_NOT_FOUND,
            )
        latest = installation.health_snapshots.first() or calculate_and_store_health_score(installation)
        history = installation.health_snapshots.all()[:10]
        return Response(
            {
                "installation": SolarInstallationSerializer(installation).data,
                "current": HealthScoreSnapshotSerializer(latest).data,
                "history": HealthScoreSnapshotSerializer(history, many=True).data,
            }
        )

    def post(self, request):
        installation_id = request.data.get("installation_id")
        installation = _get_customer_installation(request.user, installation_id)
        if not installation:
            return Response({"detail": "No solar installation found."}, status=status.HTTP_404_NOT_FOUND)
        snapshot = calculate_and_store_health_score(installation)
        return Response(HealthScoreSnapshotSerializer(snapshot).data, status=status.HTTP_201_CREATED)


class VisualInspectionListCreateView(APIView):
    """Upload a panel photograph and run server-side Gemini visual inspection."""

    permission_classes = [permissions.IsAuthenticated, IsCustomer]
    parser_classes = [MultiPartParser, FormParser]

    def get(self, request):
        installation_id = request.query_params.get("installation_id")
        qs = VisualInspection.objects.filter(requested_by=request.user.profile)
        if installation_id:
            qs = qs.filter(installation_id=installation_id)
        return Response(VisualInspectionSerializer(qs[:20], many=True).data)

    def post(self, request):
        installation_id = request.data.get("installation_id")
        installation = _get_customer_installation(request.user, installation_id)
        if not installation:
            return Response(
                {"detail": "Please register a solar installation before running an inspection."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        uploaded_image = request.FILES.get("image")
        image_url, raw_bytes, mime_type = upload_validated_image(
            uploaded_image,
            folder=f"inspections/{installation.id}",
            request=request,
        )

        report = analyze_panel_image(raw_bytes, mime_type, installation)
        inspection = VisualInspection.objects.create(
            installation=installation,
            requested_by=request.user.profile,
            image_url=image_url,
            summary=report["summary"],
            detected_issues=report["detected_issues"],
            overall_severity=report["overall_severity"],
            confidence=report["confidence"],
            recommended_action=report["recommended_action"],
            professional_inspection_recommended=report["professional_inspection_recommended"],
            disclaimer=report["disclaimer"],
            ai_provider=report["ai_provider"],
        )
        calculate_and_store_health_score(installation)
        return Response(VisualInspectionSerializer(inspection).data, status=status.HTTP_201_CREATED)


class AssistantConversationsView(APIView):
    """List AI assistant conversations or send a new prompt."""

    permission_classes = [permissions.IsAuthenticated, IsCustomer]

    def get(self, request):
        conversations = AssistantConversation.objects.filter(user=request.user).prefetch_related(
            "messages"
        )[:15]
        return Response(AssistantConversationSerializer(conversations, many=True).data)

    @transaction.atomic
    def post(self, request):
        serializer = AssistantChatInputSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data

        installation = _get_customer_installation(request.user, data.get("installation_id"))
        conv = None
        if data.get("conversation_id"):
            conv = AssistantConversation.objects.filter(
                pk=data["conversation_id"], user=request.user
            ).first()
        if not conv:
            title = data["message"][:60]
            conv = AssistantConversation.objects.create(
                user=request.user,
                installation=installation,
                title=title,
            )

        history = list(conv.messages.values("role", "content"))
        user_msg = AssistantMessage.objects.create(
            conversation=conv,
            role="user",
            content=data["message"],
        )

        reply_text, metadata = generate_assistant_reply(data["message"], installation, history)
        ai_msg = AssistantMessage.objects.create(
            conversation=conv,
            role="assistant",
            content=reply_text,
            metadata=metadata,
        )
        conv.save(update_fields=["updated_at"])

        return Response(
            {
                "conversation_id": conv.id,
                "user_message": AssistantMessageSerializer(user_msg).data,
                "assistant_message": AssistantMessageSerializer(ai_msg).data,
            },
            status=status.HTTP_201_CREATED,
        )
