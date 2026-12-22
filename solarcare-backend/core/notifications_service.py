"""Notification creation and optional Expo Push API delivery."""

import logging
import requests
from django.conf import settings

from core.models import DevicePushToken, Notification

logger = logging.getLogger(__name__)


def notify_user(user, title: str, body: str, event_type: str = "GENERAL", reference_id: str = "") -> Notification:
    """Persist an in-app notification and attempt Expo push delivery if tokens exist."""
    notif = Notification.objects.create(
        user=user,
        title=title,
        body=body,
        event_type=event_type,
        reference_id=str(reference_id),
    )

    tokens = list(
        DevicePushToken.objects.filter(user=user, is_active=True).values_list(
            "expo_push_token", flat=True
        )
    )
    if not tokens:
        return notif

    messages = [
        {
            "to": token,
            "sound": "default",
            "title": title,
            "body": body,
            "data": {"event_type": event_type, "reference_id": str(reference_id)},
        }
        for token in tokens
        if token.startswith("ExponentPushToken[") or token.startswith("ExpoPushToken[")
    ]
    if not messages:
        return notif

    headers = {"Content-Type": "application/json", "Accept": "application/json"}
    if settings.EXPO_ACCESS_TOKEN:
        headers["Authorization"] = f"Bearer {settings.EXPO_ACCESS_TOKEN}"

    try:
        requests.post(
            "https://exp.host/--/api/v2/push/send",
            json=messages,
            headers=headers,
            timeout=5,
        )
    except requests.RequestException as exc:
        logger.warning("Expo push delivery failed: %s", exc)

    return notif
