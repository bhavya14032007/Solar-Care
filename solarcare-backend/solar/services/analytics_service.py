"""Backend telemetry seeding and analytics aggregation (clearly labeled simulated vs measured)."""

from datetime import date, timedelta
from decimal import Decimal
import math
from django.utils import timezone

from solar.models import GenerationReading, SolarInstallation

INR_PER_KWH = Decimal("7.40")
CO2_KG_PER_KWH = Decimal("0.82")


def ensure_installation_telemetry(installation: SolarInstallation) -> None:
    """Seed 90 days of deterministic simulated baseline readings when none exist yet."""
    if GenerationReading.objects.filter(installation=installation).exists():
        return

    today = timezone.localdate()
    capacity = float(installation.capacity_kw)
    readings = []
    for offset in range(89, -1, -1):
        day = today - timedelta(days=offset)
        # Deterministic weather/soiling wave based on installation id and day index
        seasonal_factor = 0.86 + 0.10 * math.sin((day.toordinal() + installation.id) / 9.0)
        soiling_drag = 0.94 if offset < 12 else 0.98
        expected = round(capacity * 4.45 * seasonal_factor, 2)
        actual = round(expected * soiling_drag * (0.97 + 0.04 * math.cos(offset / 3.0)), 2)
        irradiance = round(4.8 + 1.2 * seasonal_factor, 2)
        temp = round(26.5 + 3.5 * math.sin(offset / 5.0), 1)
        readings.append(
            GenerationReading(
                installation=installation,
                date=day,
                actual_kwh=Decimal(str(actual)),
                expected_kwh=Decimal(str(expected)),
                irradiance_kwh_m2=Decimal(str(irradiance)),
                ambient_temp_c=Decimal(str(temp)),
                is_simulated=True,
            )
        )
    GenerationReading.objects.bulk_create(readings)


def get_analytics_payload(installation: SolarInstallation, period: str = "week") -> dict:
    """Compute generation KPIs, time-series points, and maintenance comparison."""
    ensure_installation_telemetry(installation)
    today = timezone.localdate()

    period_days = {"day": 1, "week": 7, "month": 30, "year": 90}.get(period.lower(), 7)
    start_date = today - timedelta(days=period_days - 1)
    qs = list(
        GenerationReading.objects.filter(
            installation=installation, date__gte=start_date, date__lte=today
        ).order_by("date")
    )

    all_30 = list(
        GenerationReading.objects.filter(
            installation=installation, date__gte=today - timedelta(days=29), date__lte=today
        ).order_by("date")
    )

    today_reading = qs[-1] if qs else None
    today_kwh = float(today_reading.actual_kwh) if today_reading else 0.0
    avg_30_kwh = (
        sum(float(r.actual_kwh) for r in all_30) / len(all_30) if all_30 else 0.0
    )
    delta_pct = round(((today_kwh - avg_30_kwh) / avg_30_kwh) * 100, 1) if avg_30_kwh > 0 else 0.0

    period_actual_total = round(sum(float(r.actual_kwh) for r in qs), 1)
    period_expected_total = round(sum(float(r.expected_kwh) for r in qs), 1)
    monthly_actual_total = round(sum(float(r.actual_kwh) for r in all_30), 1)

    performance_ratio = (
        round(min(0.99, (period_actual_total / period_expected_total) * 0.86), 2)
        if period_expected_total > 0
        else 0.84
    )
    estimated_savings_inr = round(monthly_actual_total * float(INR_PER_KWH), 0)
    co2_avoided_kg = round(monthly_actual_total * float(CO2_KG_PER_KWH), 0)

    if period.lower() == "day" and today_reading:
        # Hourly solar bell-curve derived from daily total (explicitly simulated)
        hourly_weights = [
            ("06:00", 0.02),
            ("08:00", 0.09),
            ("10:00", 0.18),
            ("12:00", 0.24),
            ("14:00", 0.22),
            ("16:00", 0.16),
            ("18:00", 0.09),
        ]
        series = [
            {
                "label": label,
                "date": today_reading.date.isoformat(),
                "actual_kwh": round(float(today_reading.actual_kwh) * w, 2),
                "expected_kwh": round(float(today_reading.expected_kwh) * w, 2),
                "is_simulated": today_reading.is_simulated,
            }
            for label, w in hourly_weights
        ]
    else:
        series = [
            {
                "label": r.date.strftime("%d %b") if period_days > 7 else r.date.strftime("%a"),
                "date": r.date.isoformat(),
                "actual_kwh": float(r.actual_kwh),
                "expected_kwh": float(r.expected_kwh),
                "is_simulated": r.is_simulated,
            }
            for r in qs
        ]

    # Before vs After latest completed maintenance comparison (or baseline split)
    from marketplace.models import Booking, BookingStatus

    last_completed = (
        Booking.objects.filter(
            installation=installation,
            status=BookingStatus.COMPLETED,
            completed_at__isnull=False,
        )
        .order_by("-completed_at")
        .first()
    )
    comparison = None
    if last_completed and last_completed.completed_at:
        comp_date = timezone.localdate(last_completed.completed_at)
        before_qs = GenerationReading.objects.filter(
            installation=installation,
            date__gte=comp_date - timedelta(days=10),
            date__lt=comp_date,
        )
        after_qs = GenerationReading.objects.filter(
            installation=installation,
            date__gt=comp_date,
            date__lte=comp_date + timedelta(days=10),
        )
        if before_qs.exists() and after_qs.exists():
            before_avg = round(sum(float(r.actual_kwh) for r in before_qs) / before_qs.count(), 1)
            after_avg = round(sum(float(r.actual_kwh) for r in after_qs) / after_qs.count(), 1)
            gain = round(((after_avg - before_avg) / before_avg) * 100, 1) if before_avg > 0 else 0.0
            comparison = {
                "before_avg_kwh_day": before_avg,
                "after_avg_kwh_day": after_avg,
                "gain_percent": gain,
                "before_window": f"{(comp_date - timedelta(days=10)).strftime('%d %b')}–{(comp_date - timedelta(days=1)).strftime('%d %b')}",
                "after_window": f"{(comp_date + timedelta(days=1)).strftime('%d %b')}–{min(today, comp_date + timedelta(days=10)).strftime('%d %b')}",
                "note": "Correlation does not automatically establish maintenance as the sole cause of generation increase.",
            }

    peak_kwh = max((p["actual_kwh"] for p in series), default=0.0)
    is_simulated = any(r.is_simulated for r in qs) if qs else True

    return {
        "installation_id": installation.id,
        "period": period.lower(),
        "is_simulated": is_simulated,
        "telemetry_label": "Simulated Baseline Telemetry" if is_simulated else "Inverter Measured",
        "kpis": {
            "today_kwh": round(today_kwh, 1),
            "today_delta_pct": delta_pct,
            "monthly_kwh": monthly_actual_total,
            "period_actual_kwh": period_actual_total,
            "period_expected_kwh": period_expected_total,
            "performance_ratio": performance_ratio,
            "estimated_savings_inr": int(estimated_savings_inr),
            "co2_avoided_kg": int(co2_avoided_kg),
            "trees_equivalent": max(1, int(co2_avoided_kg // 21)),
            "peak_kwh": round(peak_kwh, 1),
        },
        "weather": {
            "temperature_c": float(today_reading.ambient_temp_c) if today_reading else 28.0,
            "condition": "Clear Sky",
            "irradiance_kwh_m2": float(today_reading.irradiance_kwh_m2) if today_reading else 5.8,
            "is_simulated": True,
        },
        "series": series,
        "maintenance_comparison": comparison,
        "last_synced_at": timezone.now().isoformat(),
    }
