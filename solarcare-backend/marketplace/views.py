"""Views for service marketplace, verified technicians, bookings, maintenance passport, and technician jobs."""

from django.db import transaction
from django.db.models import F, Q
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework import generics, permissions, status
from rest_framework.parsers import FormParser, MultiPartParser
from rest_framework.response import Response
from rest_framework.views import APIView

from core.models import TechnicianProfile, VerificationStatus
from core.notifications_service import notify_user
from core.permissions import IsCustomer, IsTechnician, IsVerifiedTechnician
from core.storage import upload_validated_image
from marketplace.models import (
    Booking,
    BookingEvent,
    BookingPhoto,
    BookingStatus,
    MaintenanceService,
    PhotoType,
)
from marketplace.serializers import (
    BookingPhotoSerializer,
    BookingSerializer,
    CompleteBookingSerializer,
    CreateBookingSerializer,
    MaintenanceServiceSerializer,
    PublicTechnicianSerializer,
)
from solar.models import SolarInstallation
from solar.services.health_service import calculate_and_store_health_score


class ServiceListView(generics.ListAPIView):
    """List active solar maintenance service packages."""

    serializer_class = MaintenanceServiceSerializer
    permission_classes = [permissions.AllowAny]

    def get_queryset(self):
        qs = MaintenanceService.objects.filter(is_active=True)
        category = self.request.query_params.get("category")
        if category:
            qs = qs.filter(category=category.upper())
        return qs


class VerifiedTechnicianListView(generics.ListAPIView):
    """List only backend-verified technicians eligible for customer bookings."""

    serializer_class = PublicTechnicianSerializer
    permission_classes = [permissions.IsAuthenticated]

    def get_queryset(self):
        qs = (
            TechnicianProfile.objects.filter(
                verification_status=VerificationStatus.VERIFIED,
                is_available=True,
            )
            .select_related("profile")
            .order_by("distance_km", "-rating")
        )
        city = self.request.query_params.get("city")
        if city:
            qs = qs.filter(
                Q(service_area__icontains=city) | Q(profile__city__icontains=city)
            )
        return qs


class CustomerBookingListCreateView(APIView):
    """List customer bookings or create a validated new service booking."""

    permission_classes = [permissions.IsAuthenticated, IsCustomer]

    def get(self, request):
        qs = (
            Booking.objects.filter(customer=request.user.profile)
            .select_related("service", "installation", "technician__profile")
            .prefetch_related("photos", "events")
        )
        status_filter = request.query_params.get("status")
        if status_filter:
            qs = qs.filter(status=status_filter.upper())
        return Response(BookingSerializer(qs, many=True).data)

    @transaction.atomic
    def post(self, request):
        serializer = CreateBookingSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data

        installation = get_object_or_404(
            SolarInstallation, pk=data["installation_id"], owner=request.user.profile
        )
        service = get_object_or_404(MaintenanceService, pk=data["service_id"], is_active=True)

        if data["scheduled_date"] < timezone.localdate():
            return Response(
                {"scheduled_date": ["Scheduled date cannot be in the past."]},
                status=status.HTTP_400_BAD_REQUEST,
            )

        # Prevent duplicate active booking for the exact same installation, service, date, and slot
        duplicate = Booking.objects.filter(
            customer=request.user.profile,
            installation=installation,
            service=service,
            scheduled_date=data["scheduled_date"],
            time_slot=data["time_slot"],
            status__in=[BookingStatus.PENDING, BookingStatus.ACCEPTED, BookingStatus.IN_PROGRESS],
        ).exists()
        if duplicate:
            return Response(
                {"detail": "An active booking already exists for this installation and time slot."},
                status=status.HTTP_409_CONFLICT,
            )

        technician = None
        if data.get("technician_id"):
            technician = TechnicianProfile.objects.get(pk=data["technician_id"])
            conflict = Booking.objects.filter(
                technician=technician,
                scheduled_date=data["scheduled_date"],
                time_slot=data["time_slot"],
                status__in=[BookingStatus.ACCEPTED, BookingStatus.IN_PROGRESS],
            ).exists()
            if conflict:
                return Response(
                    {"detail": "The selected technician already has a booking in this time slot."},
                    status=status.HTTP_409_CONFLICT,
                )

        booking = Booking.objects.create(
            customer=request.user.profile,
            installation=installation,
            service=service,
            technician=technician,
            scheduled_date=data["scheduled_date"],
            time_slot=data["time_slot"],
            problem_description=data.get("problem_description", ""),
            service_address=f"{installation.address}, {installation.city}, {installation.state}",
            quoted_price_inr=service.price_inr,
            status=BookingStatus.PENDING,
        )
        BookingEvent.objects.create(
            booking=booking,
            actor=request.user.profile,
            status=BookingStatus.PENDING,
            note="Booking created by customer.",
        )

        notify_user(
            request.user,
            title="Booking Submitted",
            body=f"Your {service.title} booking ({booking.reference_code}) is pending technician confirmation.",
            event_type="BOOKING_CREATED",
            reference_id=str(booking.id),
        )
        if technician:
            notify_user(
                technician.profile.user,
                title="New Service Request",
                body=f"New {service.title} request ({booking.reference_code}) for {booking.scheduled_date}.",
                event_type="BOOKING_CREATED",
                reference_id=str(booking.id),
            )

        return Response(BookingSerializer(booking).data, status=status.HTTP_201_CREATED)


class BookingDetailView(APIView):
    """Retrieve booking details (permitted only to booking customer or assigned/eligible technician)."""

    def get(self, request, pk: int):
        profile = request.user.profile
        booking = get_object_or_404(
            Booking.objects.select_related(
                "service", "installation", "customer", "technician__profile"
            ).prefetch_related("photos", "events"),
            pk=pk,
        )

        is_owner = booking.customer_id == profile.id
        tech = getattr(profile, "technician_profile", None)
        is_assigned_tech = bool(tech and booking.technician_id == tech.id)
        is_open_request_for_verified_tech = bool(
            tech
            and tech.verification_status == VerificationStatus.VERIFIED
            and booking.status == BookingStatus.PENDING
            and booking.technician_id is None
        )

        if not (is_owner or is_assigned_tech or is_open_request_for_verified_tech):
            return Response({"detail": "You do not have permission to view this booking."}, status=status.HTTP_403_FORBIDDEN)

        return Response(BookingSerializer(booking).data)


class CustomerCancelBookingView(APIView):
    """Cancel an eligible customer booking (PENDING or ACCEPTED)."""

    permission_classes = [permissions.IsAuthenticated, IsCustomer]

    @transaction.atomic
    def post(self, request, pk: int):
        booking = get_object_or_404(Booking, pk=pk, customer=request.user.profile)
        if booking.status not in (BookingStatus.PENDING, BookingStatus.ACCEPTED):
            return Response(
                {"detail": f"Bookings with status {booking.status} cannot be cancelled."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        booking.status = BookingStatus.CANCELLED
        booking.save(update_fields=["status", "updated_at"])
        BookingEvent.objects.create(
            booking=booking,
            actor=request.user.profile,
            status=BookingStatus.CANCELLED,
            note="Cancelled by customer.",
        )
        if booking.technician:
            notify_user(
                booking.technician.profile.user,
                title="Booking Cancelled",
                body=f"Booking {booking.reference_code} was cancelled by the customer.",
                event_type="BOOKING_CANCELLED",
                reference_id=str(booking.id),
            )
        return Response(BookingSerializer(booking).data)


class CustomerConfirmBookingView(APIView):
    """Allow customer to confirm a completed service report."""

    permission_classes = [permissions.IsAuthenticated, IsCustomer]

    def post(self, request, pk: int):
        booking = get_object_or_404(Booking, pk=pk, customer=request.user.profile)
        if booking.status != BookingStatus.COMPLETED:
            return Response(
                {"detail": "Only completed bookings can be confirmed."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        booking.customer_confirmed = True
        booking.save(update_fields=["customer_confirmed", "updated_at"])
        return Response(BookingSerializer(booking).data)


class MaintenancePassportView(APIView):
    """Installation-specific maintenance history (Maintenance Passport)."""

    permission_classes = [permissions.IsAuthenticated, IsCustomer]

    def get(self, request, installation_id: int):
        installation = get_object_or_404(
            SolarInstallation, pk=installation_id, owner=request.user.profile
        )
        records = (
            Booking.objects.filter(
                installation=installation,
                status=BookingStatus.COMPLETED,
            )
            .select_related("service", "technician__profile")
            .prefetch_related("photos", "events")
            .order_by("-completed_at")
        )
        return Response(
            {
                "installation_id": installation.id,
                "installation_name": installation.name,
                "total_services": records.count(),
                "records": BookingSerializer(records, many=True).data,
            }
        )


# -------------------- TECHNICIAN WORKFLOWS --------------------


class TechnicianDashboardView(APIView):
    """Technician dashboard summary (handles PENDING/REJECTED verification gracefully)."""

    permission_classes = [permissions.IsAuthenticated, IsTechnician]

    def get(self, request):
        tech = get_object_or_404(TechnicianProfile, profile=request.user.profile)
        is_verified = tech.verification_status == VerificationStatus.VERIFIED

        if not is_verified:
            return Response(
                {
                    "verification_status": tech.verification_status,
                    "is_verified": False,
                    "counts": {
                        "new_requests": 0,
                        "upcoming_jobs": 0,
                        "active_jobs": 0,
                        "completed_jobs": tech.completed_jobs_count,
                    },
                    "recent_activity": [],
                    "message": (
                        "Your technician profile is pending verification. "
                        "You will be able to receive and accept jobs once verified."
                        if tech.verification_status == VerificationStatus.PENDING
                        else "Your technician verification was rejected. Please contact support."
                    ),
                }
            )

        incoming = Booking.objects.filter(
            status=BookingStatus.PENDING
        ).filter(Q(technician=tech) | Q(technician__isnull=True))

        assigned = Booking.objects.filter(technician=tech)
        upcoming_count = assigned.filter(status=BookingStatus.ACCEPTED).count()
        active_count = assigned.filter(status=BookingStatus.IN_PROGRESS).count()
        completed_qs = assigned.filter(status=BookingStatus.COMPLETED).select_related(
            "service", "installation", "customer"
        )[:5]

        return Response(
            {
                "verification_status": tech.verification_status,
                "is_verified": True,
                "counts": {
                    "new_requests": incoming.count(),
                    "upcoming_jobs": upcoming_count,
                    "active_jobs": active_count,
                    "completed_jobs": assigned.filter(status=BookingStatus.COMPLETED).count(),
                },
                "recent_activity": BookingSerializer(completed_qs, many=True).data,
            }
        )


class TechnicianRequestsView(APIView):
    """List incoming PENDING service requests for verified technicians."""

    permission_classes = [permissions.IsAuthenticated, IsVerifiedTechnician]

    def get(self, request):
        tech = request.user.profile.technician_profile
        qs = (
            Booking.objects.filter(status=BookingStatus.PENDING)
            .filter(Q(technician=tech) | Q(technician__isnull=True))
            .select_related("service", "installation", "customer")
            .prefetch_related("photos", "events")
        )
        return Response(BookingSerializer(qs, many=True).data)


class TechnicianJobsView(APIView):
    """List jobs assigned to the authenticated verified technician."""

    permission_classes = [permissions.IsAuthenticated, IsVerifiedTechnician]

    def get(self, request):
        tech = request.user.profile.technician_profile
        qs = (
            Booking.objects.filter(technician=tech)
            .select_related("service", "installation", "customer")
            .prefetch_related("photos", "events")
        )
        status_filter = request.query_params.get("status")
        if status_filter:
            statuses = [s.strip().upper() for s in status_filter.split(",") if s.strip()]
            qs = qs.filter(status__in=statuses)
        return Response(BookingSerializer(qs, many=True).data)


class TechnicianAcceptBookingView(APIView):
    """Atomically accept a pending booking and prevent duplicate/conflicting assignments."""

    permission_classes = [permissions.IsAuthenticated, IsVerifiedTechnician]

    @transaction.atomic
    def post(self, request, pk: int):
        tech = request.user.profile.technician_profile
        booking = get_object_or_404(Booking.objects.select_for_update(), pk=pk)

        if booking.status != BookingStatus.PENDING:
            return Response(
                {"detail": "This request is no longer pending."},
                status=status.HTTP_409_CONFLICT,
            )
        if booking.technician_id is not None and booking.technician_id != tech.id:
            return Response(
                {"detail": "This request was assigned to a different technician."},
                status=status.HTTP_403_FORBIDDEN,
            )

        conflict = Booking.objects.filter(
            technician=tech,
            scheduled_date=booking.scheduled_date,
            time_slot=booking.time_slot,
            status__in=[BookingStatus.ACCEPTED, BookingStatus.IN_PROGRESS],
        ).exists()
        if conflict:
            return Response(
                {"detail": "You already have an accepted or active job in this time slot."},
                status=status.HTTP_409_CONFLICT,
            )

        booking.technician = tech
        booking.status = BookingStatus.ACCEPTED
        booking.save(update_fields=["technician", "status", "updated_at"])
        BookingEvent.objects.create(
            booking=booking,
            actor=request.user.profile,
            status=BookingStatus.ACCEPTED,
            note=f"Accepted by {request.user.profile.full_name}.",
        )
        notify_user(
            booking.customer.user,
            title="Technician Assigned",
            body=f"{request.user.profile.full_name} accepted your booking {booking.reference_code}.",
            event_type="BOOKING_ACCEPTED",
            reference_id=str(booking.id),
        )
        return Response(BookingSerializer(booking).data)


class TechnicianRejectBookingView(APIView):
    """Reject a pending request assigned specifically to this technician (or release open request)."""

    permission_classes = [permissions.IsAuthenticated, IsVerifiedTechnician]

    @transaction.atomic
    def post(self, request, pk: int):
        tech = request.user.profile.technician_profile
        booking = get_object_or_404(Booking.objects.select_for_update(), pk=pk)

        if booking.status != BookingStatus.PENDING:
            return Response(
                {"detail": "Only pending requests can be rejected."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        if booking.technician_id != tech.id:
            return Response(
                {"detail": "You can only reject requests directly assigned to you."},
                status=status.HTTP_403_FORBIDDEN,
            )

        booking.status = BookingStatus.REJECTED
        booking.save(update_fields=["status", "updated_at"])
        BookingEvent.objects.create(
            booking=booking,
            actor=request.user.profile,
            status=BookingStatus.REJECTED,
            note="Rejected by technician.",
        )
        notify_user(
            booking.customer.user,
            title="Booking Update",
            body=f"Your booking {booking.reference_code} could not be fulfilled by the selected technician.",
            event_type="BOOKING_REJECTED",
            reference_id=str(booking.id),
        )
        return Response(BookingSerializer(booking).data)


class TechnicianStartJobView(APIView):
    """Transition an ACCEPTED booking assigned to the technician to IN_PROGRESS."""

    permission_classes = [permissions.IsAuthenticated, IsVerifiedTechnician]

    @transaction.atomic
    def post(self, request, pk: int):
        tech = request.user.profile.technician_profile
        booking = get_object_or_404(Booking, pk=pk, technician=tech)
        if booking.status != BookingStatus.ACCEPTED:
            return Response(
                {"detail": "Only accepted jobs can be started."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        booking.status = BookingStatus.IN_PROGRESS
        booking.started_at = timezone.now()
        booking.save(update_fields=["status", "started_at", "updated_at"])
        BookingEvent.objects.create(
            booking=booking,
            actor=request.user.profile,
            status=BookingStatus.IN_PROGRESS,
            note="Service started on site.",
        )
        notify_user(
            booking.customer.user,
            title="Service Started",
            body=f"Technician started your {booking.service.title} ({booking.reference_code}).",
            event_type="SERVICE_STARTED",
            reference_id=str(booking.id),
        )
        return Response(BookingSerializer(booking).data)


class TechnicianChecklistUpdateView(APIView):
    """Save inspection checklist progress for an active job."""

    permission_classes = [permissions.IsAuthenticated, IsVerifiedTechnician]

    def patch(self, request, pk: int):
        tech = request.user.profile.technician_profile
        booking = get_object_or_404(Booking, pk=pk, technician=tech)
        if booking.status not in (BookingStatus.ACCEPTED, BookingStatus.IN_PROGRESS):
            return Response(
                {"detail": "Checklist can only be updated on active or accepted jobs."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        checklist = request.data.get("checklist_data")
        if not isinstance(checklist, list):
            return Response(
                {"checklist_data": ["Must be a list of checklist items."]},
                status=status.HTTP_400_BAD_REQUEST,
            )
        booking.checklist_data = checklist
        if "technician_observations" in request.data:
            booking.technician_observations = str(request.data["technician_observations"])
        booking.save(update_fields=["checklist_data", "technician_observations", "updated_at"])
        return Response(BookingSerializer(booking).data)


class TechnicianUploadBookingPhotoView(APIView):
    """Upload validated BEFORE / AFTER service photographs for an assigned job."""

    permission_classes = [permissions.IsAuthenticated, IsVerifiedTechnician]
    parser_classes = [MultiPartParser, FormParser]

    def post(self, request, pk: int):
        tech = request.user.profile.technician_profile
        booking = get_object_or_404(Booking, pk=pk, technician=tech)
        if booking.status not in (BookingStatus.ACCEPTED, BookingStatus.IN_PROGRESS):
            return Response(
                {"detail": "Photos can only be uploaded for accepted or in-progress jobs."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        photo_type = str(request.data.get("photo_type", PhotoType.BEFORE)).upper()
        if photo_type not in (PhotoType.BEFORE, PhotoType.AFTER, PhotoType.DIAGNOSTIC):
            return Response(
                {"photo_type": ["Invalid photo_type. Use BEFORE, AFTER, or DIAGNOSTIC."]},
                status=status.HTTP_400_BAD_REQUEST,
            )

        image_url, _, _ = upload_validated_image(
            request.FILES.get("image"),
            folder=f"bookings/{booking.id}/{photo_type.lower()}",
            request=request,
        )
        photo = BookingPhoto.objects.create(
            booking=booking,
            uploaded_by=request.user.profile,
            photo_type=photo_type,
            image_url=image_url,
            caption=str(request.data.get("caption", "")),
        )
        return Response(BookingPhotoSerializer(photo).data, status=status.HTTP_201_CREATED)


class TechnicianCompleteJobView(APIView):
    """Submit final inspection report and mark an IN_PROGRESS job as COMPLETED."""

    permission_classes = [permissions.IsAuthenticated, IsVerifiedTechnician]

    @transaction.atomic
    def post(self, request, pk: int):
        tech = request.user.profile.technician_profile
        booking = get_object_or_404(Booking.objects.select_for_update(), pk=pk, technician=tech)
        if booking.status != BookingStatus.IN_PROGRESS:
            return Response(
                {"detail": "Job must be IN_PROGRESS before submitting completion report."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        serializer = CompleteBookingSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data

        if "checklist_data" in data:
            booking.checklist_data = data["checklist_data"]
        booking.technician_observations = data["technician_observations"]
        booking.recommendations = data.get("recommendations", "")
        booking.status = BookingStatus.COMPLETED
        booking.completed_at = timezone.now()
        booking.save()

        TechnicianProfile.objects.filter(pk=tech.pk).update(
            completed_jobs_count=F("completed_jobs_count") + 1
        )
        BookingEvent.objects.create(
            booking=booking,
            actor=request.user.profile,
            status=BookingStatus.COMPLETED,
            note="Service report submitted and job completed.",
        )
        calculate_and_store_health_score(booking.installation)

        notify_user(
            booking.customer.user,
            title="Service Completed",
            body=f"{booking.service.title} ({booking.reference_code}) is complete. View your Maintenance Passport.",
            event_type="SERVICE_COMPLETED",
            reference_id=str(booking.id),
        )
        return Response(BookingSerializer(booking).data)
