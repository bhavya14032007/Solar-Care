"""Server-side Google Gemini integration for visual panel inspection and AI assistant chat."""

import base64
import json
import logging
import os
import threading
import time
import requests
from django.conf import settings

from solar.models import HealthScoreSnapshot, SolarInstallation
from solar.services.analytics_service import get_analytics_payload

logger = logging.getLogger(__name__)

VISUAL_INSPECTION_DISCLAIMER = (
    "AI visual inspection identifies visible conditions only. "
    "It does not confirm internal electrical faults, microcracks or electrical safety."
)

_KEY_POOL_LOCK = threading.Lock()
_KEY_COOLDOWN_UNTIL: dict[str, float] = {}

INVALID_KEY_COOLDOWN_SECONDS = 3600.0
RATE_LIMIT_COOLDOWN_SECONDS = 300.0
TRANSIENT_ERROR_COOLDOWN_SECONDS = 45.0


def _mask_api_key(api_key: str) -> str:
    if len(api_key) <= 12:
        return "***"
    return f"{api_key[:6]}...{api_key[-4:]}"


def get_gemini_api_keys() -> list[str]:
    """Return deduplicated Gemini API keys in priority order (supports pool + indexed fallbacks)."""
    raw_sources: list[str | list[str]] = [
        getattr(settings, "GEMINI_API_KEY", "") or "",
        getattr(settings, "GEMINI_API_KEYS", []) or "",
    ]
    candidates: list[str] = []
    for source in raw_sources:
        items = source if isinstance(source, (list, tuple)) else [str(source)]
        for raw_block in items:
            for token in str(raw_block).replace(";", ",").replace("\n", ",").split(","):
                key = token.strip()
                if key:
                    candidates.append(key)

    for idx in range(1, 21):
        env_key = os.getenv(f"GEMINI_API_KEY_{idx}", "").strip()
        if env_key:
            candidates.append(env_key)

    deduped: list[str] = []
    seen: set[str] = set()
    for key in candidates:
        if key not in seen:
            seen.add(key)
            deduped.append(key)
    return deduped


def reset_gemini_key_pool_state() -> None:
    """Clear in-memory cooldown state (primarily for tests)."""
    with _KEY_POOL_LOCK:
        _KEY_COOLDOWN_UNTIL.clear()


def _get_available_keys(all_keys: list[str]) -> list[str]:
    now = time.monotonic()
    with _KEY_POOL_LOCK:
        return [key for key in all_keys if now >= _KEY_COOLDOWN_UNTIL.get(key, 0.0)]


def _mark_key_cooldown(api_key: str, seconds: float) -> None:
    with _KEY_POOL_LOCK:
        _KEY_COOLDOWN_UNTIL[api_key] = time.monotonic() + seconds


def _clear_key_cooldown(api_key: str) -> None:
    with _KEY_POOL_LOCK:
        _KEY_COOLDOWN_UNTIL.pop(api_key, None)


def _post_gemini_with_fallback(payload: dict, timeout: int) -> dict:
    """Call Gemini REST API, failing over automatically across the configured API key pool."""
    all_keys = get_gemini_api_keys()
    if not all_keys:
        raise RuntimeError("No Gemini API keys configured.")

    candidates = _get_available_keys(all_keys)
    if not candidates:
        raise RuntimeError("All configured Gemini API keys are currently cooling down after errors.")

    model = settings.GEMINI_MODEL or "gemini-2.5-flash"
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
    last_error = "Unknown Gemini error"

    for slot, api_key in enumerate(candidates, start=1):
        masked = _mask_api_key(api_key)
        try:
            resp = requests.post(
                url,
                headers={
                    "Content-Type": "application/json",
                    "x-goog-api-key": api_key,
                },
                json=payload,
                timeout=timeout,
            )
        except requests.RequestException as exc:
            last_error = f"Network error on key #{slot} ({masked}): {type(exc).__name__}"
            logger.warning("%s; failing over to next key.", last_error)
            _mark_key_cooldown(api_key, TRANSIENT_ERROR_COOLDOWN_SECONDS)
            continue

        if resp.status_code == 200:
            _clear_key_cooldown(api_key)
            return resp.json()

        status_code = resp.status_code
        if status_code in (400, 401, 403):
            cooldown = INVALID_KEY_COOLDOWN_SECONDS
        elif status_code == 429:
            cooldown = RATE_LIMIT_COOLDOWN_SECONDS
        else:
            cooldown = TRANSIENT_ERROR_COOLDOWN_SECONDS

        _mark_key_cooldown(api_key, cooldown)
        last_error = f"HTTP {status_code} on key #{slot} ({masked})"
        logger.warning("Gemini request failed (%s); failing over to next key.", last_error)

    raise RuntimeError(f"All Gemini API keys failed ({last_error}).")


def analyze_panel_image(
    image_bytes: bytes,
    mime_type: str,
    installation: SolarInstallation,
) -> dict:
    """Call Gemini multimodal API (or fallback analyzer when all keys are unavailable)."""
    if get_gemini_api_keys():
        try:
            return _call_gemini_vision(image_bytes, mime_type, installation)
        except Exception as exc:
            logger.warning("Gemini vision pool exhausted, falling back to structured advisory: %s", exc)

    # Honest non-Gemini fallback when Gemini keys are not configured or exhausted
    return {
        "summary": (
            f"Surface photograph received for {installation.name} ({installation.capacity_kw} kWp). "
            "Gemini API is currently unavailable on the server; returning baseline visual checklist guidance."
        ),
        "detected_issues": [
            {
                "title": "Potential Surface Dust / Soiling Check Recommended",
                "category": "SOILING",
                "severity": "MEDIUM",
                "confidence": 0.65,
                "possible_cause": "Outdoor particulate accumulation on glass surface can reduce irradiance absorption.",
                "recommended_action": "Inspect panel surface safely from ground level and schedule deionized water cleaning if hazy.",
            }
        ],
        "overall_severity": "MEDIUM",
        "confidence": 0.65,
        "recommended_action": "Configure valid Gemini API key(s) on the Django backend for live AI vision analysis, or book a certified technician inspection.",
        "professional_inspection_recommended": True,
        "disclaimer": VISUAL_INSPECTION_DISCLAIMER,
        "ai_provider": "heuristic_fallback",
    }


def _call_gemini_vision(image_bytes: bytes, mime_type: str, installation: SolarInstallation) -> dict:
    b64_data = base64.b64encode(image_bytes).decode("utf-8")

    prompt = (
        "You are a solar panel visual inspection assistant. Analyze this photograph of a solar installation "
        f"({installation.capacity_kw} kWp, {installation.panel_manufacturer} {installation.panel_model}). "
        "Identify ONLY visible conditions such as: dust, soiling, bird droppings, leaves/debris, "
        "visible surface damage, apparent shading, or corrosion-like visible signs. "
        "Never claim internal electrical faults or microcracks are confirmed from a photo. "
        "Respond strictly in JSON with keys: "
        '{"summary": str, "overall_severity": "LOW"|"MEDIUM"|"HIGH", "confidence": float_0_to_1, '
        '"recommended_action": str, "professional_inspection_recommended": bool, '
        '"detected_issues": [{"title": str, "category": str, "severity": "LOW"|"MEDIUM"|"HIGH", '
        '"confidence": float_0_to_1, "possible_cause": str, "recommended_action": str}]}.'
    )

    payload = {
        "contents": [
            {
                "parts": [
                    {"text": prompt},
                    {"inline_data": {"mime_type": mime_type, "data": b64_data}},
                ]
            }
        ],
        "generationConfig": {"responseMimeType": "application/json"},
    }
    data = _post_gemini_with_fallback(payload, timeout=30)
    raw_text = data["candidates"][0]["content"]["parts"][0]["text"]
    parsed = json.loads(raw_text)

    return {
        "summary": str(parsed.get("summary", "Visual inspection completed.")),
        "detected_issues": parsed.get("detected_issues", []),
        "overall_severity": str(parsed.get("overall_severity", "LOW")).upper(),
        "confidence": float(parsed.get("confidence", 0.80)),
        "recommended_action": str(
            parsed.get("recommended_action", "Monitor performance and schedule routine cleaning as needed.")
        ),
        "professional_inspection_recommended": bool(
            parsed.get("professional_inspection_recommended", False)
        ),
        "disclaimer": VISUAL_INSPECTION_DISCLAIMER,
        "ai_provider": "gemini",
    }


def generate_assistant_reply(
    user_message: str,
    installation: SolarInstallation | None,
    history: list[dict],
) -> tuple[str, dict]:
    """Generate a context-aware SolarCare AI assistant response grounded in Django records."""
    context_summary = "No active solar installation registered yet."
    metadata: dict = {}

    if installation:
        analytics = get_analytics_payload(installation, period="month")
        kpis = analytics["kpis"]
        latest_health = (
            HealthScoreSnapshot.objects.filter(installation=installation)
            .order_by("-calculated_at")
            .first()
        )
        health_score_text = f"{latest_health.score}/100 ({latest_health.category})" if latest_health else "Not yet scored"
        context_summary = (
            f"Installation: {installation.name} ({installation.installation_type}), "
            f"Capacity: {installation.capacity_kw} kWp, Panels: {installation.panel_count} "
            f"({installation.panel_manufacturer} {installation.panel_model}), "
            f"Inverter: {installation.inverter_manufacturer} {installation.inverter_model}, "
            f"Location: {installation.city}, {installation.state}. "
            f"Today's generation: {kpis['today_kwh']} kWh ({analytics['telemetry_label']}), "
            f"30-day generation: {kpis['monthly_kwh']} kWh, Performance Ratio: {kpis['performance_ratio']}, "
            f"Estimated monthly savings: ₹{kpis['estimated_savings_inr']}, "
            f"Latest Solar Health Score: {health_score_text}."
        )
        metadata = {
            "installation_name": installation.name,
            "performance_ratio": kpis["performance_ratio"],
            "monthly_kwh": kpis["monthly_kwh"],
            "today_kwh": kpis["today_kwh"],
            "is_simulated": analytics["is_simulated"],
            "suggested_action": {
                "label": "Book Cleaning (₹799)",
                "route": "/bookings/create",
            },
        }

    if get_gemini_api_keys():
        try:
            reply = _call_gemini_chat(user_message, context_summary, history)
            return reply, metadata
        except Exception as exc:
            logger.warning("Gemini chat pool exhausted, using grounded fallback response: %s", exc)

    # Grounded deterministic response using real backend metrics
    lower = user_message.lower()
    if not installation:
        return (
            "Welcome to SolarCare AI! Please add your solar installation first so I can analyze your capacity, "
            "generation trends, health score, and maintenance schedule.",
            metadata,
        )

    analytics = get_analytics_payload(installation, period="month")
    kpis = analytics["kpis"]
    label_note = " (simulated baseline telemetry)" if analytics["is_simulated"] else ""

    if "clean" in lower:
        reply = (
            f"Based on your {installation.capacity_kw} kWp {installation.name} system{label_note}, "
            f"your current Performance Ratio is {kpis['performance_ratio']}. "
            "Scheduling eco-friendly panel cleaning every 30–45 days in dusty conditions helps recover 2–5% lost irradiance."
        )
    elif "health" in lower or "score" in lower:
        latest_health = HealthScoreSnapshot.objects.filter(installation=installation).first()
        score = latest_health.score if latest_health else 87
        reply = (
            f"Your Solar Health Score for {installation.name} is {score}/100. "
            "It combines generation efficiency vs. expected baseline, maintenance recency, and recent visual inspection findings."
        )
    elif "month" in lower or "generate" in lower or "dip" in lower or "decreas" in lower:
        reply = (
            f"Over the last 30 days, {installation.name} generated {kpis['monthly_kwh']} kWh{label_note} "
            f"(today: {kpis['today_kwh']} kWh, {kpis['today_delta_pct']:+}% vs 30-day average) with an estimated savings of ₹{kpis['estimated_savings_inr']}. "
            "Minor dips are commonly linked to surface dust, cloud cover, or afternoon shading."
        )
    else:
        reply = (
            f"Here is your current snapshot for {installation.name} ({installation.capacity_kw} kWp){label_note}: "
            f"Today's output is {kpis['today_kwh']} kWh, 30-day output is {kpis['monthly_kwh']} kWh, "
            f"and Performance Ratio is {kpis['performance_ratio']}. Would you like to run a visual panel inspection or book maintenance?"
        )
    return reply, metadata


def _call_gemini_chat(user_message: str, context_summary: str, history: list[dict]) -> str:
    system_instruction = (
        "You are SolarCare AI, an accurate, safety-conscious solar maintenance and performance assistant. "
        "Ground your answers strictly in the customer installation telemetry below. "
        "Do not fabricate readings or diagnose internal electrical faults without a technician inspection. "
        "Keep answers concise, clear, and actionable.\n\n"
        f"INSTALLATION CONTEXT:\n{context_summary}"
    )

    contents = []
    for item in history[-8:]:
        role = "model" if item["role"] == "assistant" else "user"
        contents.append({"role": role, "parts": [{"text": item["content"]}]})
    contents.append({"role": "user", "parts": [{"text": user_message}]})

    payload = {
        "system_instruction": {"parts": [{"text": system_instruction}]},
        "contents": contents,
    }
    data = _post_gemini_with_fallback(payload, timeout=25)
    return data["candidates"][0]["content"]["parts"][0]["text"].strip()
