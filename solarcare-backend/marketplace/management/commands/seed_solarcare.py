"""Management command to seed SolarCare maintenance service packages and verified demo technicians."""

from datetime import date, timedelta
from decimal import Decimal
import uuid
from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand
from django.utils import timezone

from core.models import TechnicianProfile, UserProfile, UserRole, VerificationStatus
from marketplace.models import Booking, BookingEvent, BookingStatus, MaintenanceService, ServiceCategory
from solar.models import SolarInstallation
from solar.services.analytics_service import ensure_installation_telemetry
from solar.services.health_service import calculate_and_store_health_score

User = get_user_model()


class Command(BaseCommand):
    help = "Seed initial SolarCare maintenance services, verified technicians, and sample demo data."

    def handle(self, *args, **options):
        services_data = [
            {
                "slug": "comprehensive-solar-om",
                "title": "Comprehensive Solar O&M",
                "category": ServiceCategory.PREVENTIVE_MAINTENANCE,
                "description": "Full cleaning, inverter & electrical check, thermal scan.",
                "price_inr": Decimal("2499.00"),
                "estimated_duration_mins": 150,
                "whats_included": [
                    "Deionized water panel wash",
                    "25-point physical & mounting audit",
                    "Inverter & DC/AC thermal check",
                    "Digital Maintenance Passport report",
                ],
                "is_featured": True,
            },
            {
                "slug": "solar-panel-cleaning",
                "title": "Solar Panel Cleaning",
                "category": ServiceCategory.CLEANING,
                "description": "Eco-friendly deionized water wash.",
                "price_inr": Decimal("799.00"),
                "estimated_duration_mins": 90,
                "whats_included": [
                    "Soft-bristle & deionized water wash",
                    "Bird dropping & debris removal",
                    "Before & after visual photo report",
                ],
                "is_featured": False,
            },
            {
                "slug": "general-solar-inspection",
                "title": "General Inspection",
                "category": ServiceCategory.GENERAL_INSPECTION,
                "description": "25-point physical & output audit.",
                "price_inr": Decimal("599.00"),
                "estimated_duration_mins": 60,
                "whats_included": [
                    "Array glass & frame surface inspection",
                    "Mounting structure & fastener check",
                    "Shading & output variance check",
                ],
                "is_featured": False,
            },
            {
                "slug": "inverter-inspection",
                "title": "Inverter Inspection",
                "category": ServiceCategory.INVERTER_INSPECTION,
                "description": "Firmware, DC/AC & thermal check.",
                "price_inr": Decimal("699.00"),
                "estimated_duration_mins": 45,
                "whats_included": [
                    "Inverter fault log & status review",
                    "Ventilation & heatsink cleaning",
                    "Visual DC/AC isolator inspection",
                ],
                "is_featured": False,
            },
            {
                "slug": "performance-assessment",
                "title": "Performance Assessment",
                "category": ServiceCategory.PERFORMANCE_ASSESSMENT,
                "description": "Irradiance-adjusted generation & string efficiency review.",
                "price_inr": Decimal("999.00"),
                "estimated_duration_mins": 90,
                "whats_included": [
                    "Expected vs actual yield audit",
                    "Shading impact assessment",
                    "Maintenance optimization plan",
                ],
                "is_featured": False,
            },
        ]

        created_services = 0
        for item in services_data:
            _, created = MaintenanceService.objects.update_or_create(
                slug=item["slug"],
                defaults=item,
            )
            if created:
                created_services += 1

        demo_techs = [
            {
                "email": "rajesh.sharma@solarcare.demo",
                "full_name": "Rajesh Sharma",
                "city": "Pune",
                "state": "Maharashtra",
                "experience_years": 6,
                "skills": ["Panel Cleaning", "General Inspection", "Preventive Maintenance"],
                "service_area": "Pune, Pimpri-Chinchwad",
                "bio": "Certified rooftop solar O&M specialist with 6+ years residential and commercial experience.",
                "rating": Decimal("4.90"),
                "completed_jobs_count": 142,
                "distance_km": Decimal("2.4"),
            },
            {
                "email": "amit.kulkarni@solarcare.demo",
                "full_name": "Amit Kulkarni",
                "city": "Pune",
                "state": "Maharashtra",
                "experience_years": 5,
                "skills": ["Inverter Inspection", "Performance Assessment", "General Inspection"],
                "service_area": "Pune, Baner, Hinjewadi",
                "bio": "Solar inverter diagnostics and preventive maintenance technician.",
                "rating": Decimal("4.80"),
                "completed_jobs_count": 98,
                "distance_km": Decimal("3.8"),
            },
        ]

        for t in demo_techs:
            user, created = User.objects.get_or_create(
                username=t["email"],
                defaults={"email": t["email"]},
            )
            if created:
                user.set_password("SolarCareDemo123!")
                user.save()
            profile, _ = UserProfile.objects.get_or_create(
                user=user,
                defaults={
                    "supabase_uid": f"demo-tech-{uuid.uuid4().hex[:12]}",
                    "full_name": t["full_name"],
                    "city": t["city"],
                    "state": t["state"],
                    "role": UserRole.TECHNICIAN,
                    "onboarding_completed": True,
                },
            )
            TechnicianProfile.objects.update_or_create(
                profile=profile,
                defaults={
                    "verification_status": VerificationStatus.VERIFIED,
                    "experience_years": t["experience_years"],
                    "skills": t["skills"],
                    "service_area": t["service_area"],
                    "bio": t["bio"],
                    "rating": t["rating"],
                    "completed_jobs_count": t["completed_jobs_count"],
                    "distance_km": t["distance_km"],
                    "is_available": True,
                    "verified_at": timezone.now(),
                },
            )

        # Optional Demo Customer with one installation + 1 completed maintenance record
        cust_email = "demo.customer@solarcare.demo"
        cust_user, cust_created = User.objects.get_or_create(
            username=cust_email,
            defaults={"email": cust_email},
        )
        if cust_created:
            cust_user.set_password("SolarCareDemo123!")
            cust_user.save()
        cust_profile, _ = UserProfile.objects.get_or_create(
            user=cust_user,
            defaults={
                "supabase_uid": f"demo-cust-{uuid.uuid4().hex[:12]}",
                "full_name": "Bhavya Sharma",
                "city": "Pune",
                "state": "Maharashtra",
                "role": UserRole.CUSTOMER,
                "onboarding_completed": True,
            },
        )
        if not SolarInstallation.objects.filter(owner=cust_profile).exists():
            inst = SolarInstallation.objects.create(
                owner=cust_profile,
                name="Roof Array • Pune",
                installation_type="RESIDENTIAL",
                address="42 Green Valley Road, Kothrud",
                city="Pune",
                state="Maharashtra",
                capacity_kw=Decimal("10.00"),
                installation_date=date(2024, 3, 15),
                panel_manufacturer="Waaree",
                panel_model="Bi-55 540Wp",
                inverter_manufacturer="Growatt",
                inverter_model="MOD 10KTL3-X",
                panel_count=20,
                is_active=True,
            )
            ensure_installation_telemetry(inst)
            cleaning = MaintenanceService.objects.get(slug="solar-panel-cleaning")
            tech_profile = TechnicianProfile.objects.filter(
                verification_status=VerificationStatus.VERIFIED
            ).first()
            completed_at = timezone.now() - timedelta(days=14)
            b = Booking.objects.create(
                customer=cust_profile,
                installation=inst,
                service=cleaning,
                technician=tech_profile,
                scheduled_date=timezone.localdate() - timedelta(days=14),
                time_slot="09:00 AM - 11:00 AM",
                problem_description="Routine quarterly panel wash.",
                status=BookingStatus.COMPLETED,
                service_address=f"{inst.address}, {inst.city}, {inst.state}",
                quoted_price_inr=cleaning.price_inr,
                technician_observations="Removed light dust accumulation across Array B; surface glass intact.",
                recommendations="Next routine cleaning recommended in 30-45 days.",
                customer_confirmed=True,
                started_at=completed_at - timedelta(hours=1),
                completed_at=completed_at,
            )
            BookingEvent.objects.create(
                booking=b,
                actor=tech_profile.profile if tech_profile else None,
                status=BookingStatus.COMPLETED,
                note="Demo seeded maintenance record.",
            )
            calculate_and_store_health_score(inst)

        self.stdout.write(
            self.style.SUCCESS(
                f"Seeded SolarCare services ({created_services} new), verified demo technicians, and demo installation."
            )
        )
