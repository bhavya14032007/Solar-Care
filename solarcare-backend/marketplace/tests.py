"""End-to-end tests for marketplace, bookings, atomic acceptance, checklists, photos, and passport."""

from datetime import timedelta
import io
from PIL import Image
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from django.test import override_settings
from django.urls import reverse
from django.utils import timezone
from rest_framework import status
from rest_framework.test import APITestCase

from core.models import TechnicianProfile, VerificationStatus
from marketplace.models import MaintenanceService


def make_test_jpeg_bytes() -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (64, 64), color=(22, 163, 74)).save(buf, format="JPEG")
    return buf.getvalue()


@override_settings(DEBUG=True, SUPABASE_URL="", SUPABASE_JWT_SECRET="")
class MarketplaceBookingWorkflowTests(APITestCase):
    def setUp(self):
        call_command("seed_solarcare")
        self.service = MaintenanceService.objects.first()

        cust_reg = self.client.post(
            reverse("auth-dev-register"),
            {
                "email": "cust.booking@example.com",
                "password": "Password123!",
                "full_name": "Neha Joshi",
                "role": "CUSTOMER",
            },
            format="json",
        )
        self.cust_token = cust_reg.data["access_token"]

        tech_reg = self.client.post(
            reverse("auth-dev-register"),
            {
                "email": "tech.verified@example.com",
                "password": "Password123!",
                "full_name": "Rohan Verma",
                "role": "TECHNICIAN",
            },
            format="json",
        )
        self.tech_token = tech_reg.data["access_token"]
        self.tech_profile = TechnicianProfile.objects.get(profile__user__email="tech.verified@example.com")
        self.tech_profile.verification_status = VerificationStatus.VERIFIED
        self.tech_profile.save()

        self.client.credentials(HTTP_AUTHORIZATION=f"Bearer {self.cust_token}")
        inst = self.client.post(
            reverse("installation-list"),
            {
                "name": "Terrace 5kW",
                "installation_type": "RESIDENTIAL",
                "address": "99 Sun Ave",
                "city": "Pune",
                "state": "Maharashtra",
                "capacity_kw": "5.00",
                "installation_date": "2024-01-10",
                "panel_manufacturer": "Tata Power Solar",
                "panel_model": "Mono 500W",
                "inverter_manufacturer": "Sungrow",
                "inverter_model": "SG5K",
                "panel_count": 10,
            },
            format="json",
        )
        self.inst_id = inst.data["id"]

    def test_full_booking_to_maintenance_passport_lifecycle(self):
        tomorrow = (timezone.localdate() + timedelta(days=1)).isoformat()

        # 1. Customer creates booking
        self.client.credentials(HTTP_AUTHORIZATION=f"Bearer {self.cust_token}")
        booking_resp = self.client.post(
            reverse("customer-bookings"),
            {
                "installation_id": self.inst_id,
                "service_id": self.service.id,
                "technician_id": self.tech_profile.id,
                "scheduled_date": tomorrow,
                "time_slot": "09:00 AM - 11:00 AM",
                "problem_description": "Dust buildup on lower row.",
            },
            format="json",
        )
        self.assertEqual(booking_resp.status_code, status.HTTP_201_CREATED)
        booking_id = booking_resp.data["id"]

        # Duplicate submission in same slot returns 409
        dup_resp = self.client.post(
            reverse("customer-bookings"),
            {
                "installation_id": self.inst_id,
                "service_id": self.service.id,
                "technician_id": self.tech_profile.id,
                "scheduled_date": tomorrow,
                "time_slot": "09:00 AM - 11:00 AM",
            },
            format="json",
        )
        self.assertEqual(dup_resp.status_code, status.HTTP_409_CONFLICT)

        # 2. Technician views request, accepts, starts, updates checklist, uploads photos, completes
        self.client.credentials(HTTP_AUTHORIZATION=f"Bearer {self.tech_token}")
        reqs = self.client.get(reverse("technician-requests"))
        self.assertEqual(reqs.status_code, status.HTTP_200_OK)
        self.assertEqual(len(reqs.data), 1)

        acc = self.client.post(reverse("technician-accept", args=[booking_id]))
        self.assertEqual(acc.status_code, status.HTTP_200_OK)
        self.assertEqual(acc.data["status"], "ACCEPTED")

        start = self.client.post(reverse("technician-start", args=[booking_id]))
        self.assertEqual(start.status_code, status.HTTP_200_OK)
        self.assertEqual(start.data["status"], "IN_PROGRESS")

        checklist_items = start.data["checklist_data"]
        for item in checklist_items:
            item["completed"] = True
        chk = self.client.patch(
            reverse("technician-checklist", args=[booking_id]),
            {"checklist_data": checklist_items},
            format="json",
        )
        self.assertEqual(chk.status_code, status.HTTP_200_OK)

        before_photo = SimpleUploadedFile("before.jpg", make_test_jpeg_bytes(), content_type="image/jpeg")
        p1 = self.client.post(
            reverse("technician-photos", args=[booking_id]),
            {"photo_type": "BEFORE", "image": before_photo, "caption": "Before wash"},
            format="multipart",
        )
        self.assertEqual(p1.status_code, status.HTTP_201_CREATED)

        after_photo = SimpleUploadedFile("after.jpg", make_test_jpeg_bytes(), content_type="image/jpeg")
        p2 = self.client.post(
            reverse("technician-photos", args=[booking_id]),
            {"photo_type": "AFTER", "image": after_photo, "caption": "After wash"},
            format="multipart",
        )
        self.assertEqual(p2.status_code, status.HTTP_201_CREATED)

        comp = self.client.post(
            reverse("technician-complete", args=[booking_id]),
            {
                "checklist_data": checklist_items,
                "technician_observations": "Panels cleaned and inspected; mounting tight.",
                "recommendations": "Schedule next clean in 45 days.",
            },
            format="json",
        )
        self.assertEqual(comp.status_code, status.HTTP_200_OK)
        self.assertEqual(comp.data["status"], "COMPLETED")

        # 3. Customer confirms service and checks Maintenance Passport
        self.client.credentials(HTTP_AUTHORIZATION=f"Bearer {self.cust_token}")
        confirm_resp = self.client.post(reverse("booking-confirm", args=[booking_id]))
        self.assertEqual(confirm_resp.status_code, status.HTTP_200_OK)
        self.assertTrue(confirm_resp.data["customer_confirmed"])

        passport = self.client.get(reverse("maintenance-passport", args=[self.inst_id]))
        self.assertEqual(passport.status_code, status.HTTP_200_OK)
        self.assertEqual(passport.data["total_services"], 1)
        self.assertEqual(len(passport.data["records"][0]["photos"]), 2)

    def test_customer_cancel_and_technician_reject(self):
        day_after = (timezone.localdate() + timedelta(days=2)).isoformat()
        self.client.credentials(HTTP_AUTHORIZATION=f"Bearer {self.cust_token}")
        b1 = self.client.post(
            reverse("customer-bookings"),
            {
                "installation_id": self.inst_id,
                "service_id": self.service.id,
                "technician_id": self.tech_profile.id,
                "scheduled_date": day_after,
                "time_slot": "11:30 AM - 01:30 PM",
            },
            format="json",
        )
        self.assertEqual(b1.status_code, status.HTTP_201_CREATED)
        cancel_resp = self.client.post(reverse("booking-cancel", args=[b1.data["id"]]))
        self.assertEqual(cancel_resp.status_code, status.HTTP_200_OK)
        self.assertEqual(cancel_resp.data["status"], "CANCELLED")

        b2 = self.client.post(
            reverse("customer-bookings"),
            {
                "installation_id": self.inst_id,
                "service_id": self.service.id,
                "technician_id": self.tech_profile.id,
                "scheduled_date": day_after,
                "time_slot": "02:30 PM - 04:30 PM",
            },
            format="json",
        )
        self.assertEqual(b2.status_code, status.HTTP_201_CREATED)
        self.client.credentials(HTTP_AUTHORIZATION=f"Bearer {self.tech_token}")
        rej_resp = self.client.post(reverse("technician-reject", args=[b2.data["id"]]))
        self.assertEqual(rej_resp.status_code, status.HTTP_200_OK)
        self.assertEqual(rej_resp.data["status"], "REJECTED")
