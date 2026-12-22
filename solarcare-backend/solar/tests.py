"""Tests for installations, analytics, health scores, visual inspection uploads, and AI assistant."""

import io
import os
from types import SimpleNamespace
from unittest.mock import patch
from PIL import Image
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import override_settings
from django.urls import reverse
from rest_framework import status
from rest_framework.test import APITestCase

from solar.services.gemini_service import (
    get_gemini_api_keys,
    reset_gemini_key_pool_state,
)


def make_test_png_bytes() -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (64, 64), color=(34, 139, 34)).save(buf, format="PNG")
    return buf.getvalue()


@override_settings(DEBUG=True, SUPABASE_URL="", SUPABASE_JWT_SECRET="")
class SolarWorkflowTests(APITestCase):
    def setUp(self):
        reg = self.client.post(
            reverse("auth-dev-register"),
            {
                "email": "solar.owner@example.com",
                "password": "Password123!",
                "full_name": "Bhavy Sharma",
                "role": "CUSTOMER",
            },
            format="json",
        )
        self.token = reg.data["access_token"]
        self.client.credentials(HTTP_AUTHORIZATION=f"Bearer {self.token}")

    def test_installation_analytics_health_inspection_and_assistant(self):
        inst_resp = self.client.post(
            reverse("installation-list"),
            {
                "name": "Home Rooftop Array",
                "installation_type": "RESIDENTIAL",
                "address": "12 Solar Lane",
                "city": "Pune",
                "state": "Maharashtra",
                "capacity_kw": "10.00",
                "installation_date": "2024-05-01",
                "panel_manufacturer": "Waaree",
                "panel_model": "Bi-55",
                "inverter_manufacturer": "Growatt",
                "inverter_model": "MOD 10K",
                "panel_count": 20,
            },
            format="json",
        )
        self.assertEqual(inst_resp.status_code, status.HTTP_201_CREATED)
        inst_id = inst_resp.data["id"]

        dash_resp = self.client.get(reverse("customer-dashboard"))
        self.assertEqual(dash_resp.status_code, status.HTTP_200_OK)
        self.assertTrue(dash_resp.data["has_installation"])
        self.assertTrue(dash_resp.data["analytics"]["is_simulated"])

        for period in ("day", "week", "month", "year"):
            ana_resp = self.client.get(reverse("solar-analytics"), {"period": period})
            self.assertEqual(ana_resp.status_code, status.HTTP_200_OK)
            self.assertGreater(len(ana_resp.data["series"]), 0)

        health_resp = self.client.get(reverse("solar-health"))
        self.assertEqual(health_resp.status_code, status.HTTP_200_OK)
        self.assertGreaterEqual(health_resp.data["current"]["score"], 10)
        self.assertLessEqual(health_resp.data["current"]["score"], 100)

        # Invalid upload must fail validation
        bad_file = SimpleUploadedFile("bad.txt", b"not an image", content_type="text/plain")
        bad_insp = self.client.post(
            reverse("visual-inspections"),
            {"installation_id": inst_id, "image": bad_file},
            format="multipart",
        )
        self.assertEqual(bad_insp.status_code, status.HTTP_400_BAD_REQUEST)

        # Valid PNG upload succeeds
        good_file = SimpleUploadedFile("panel.png", make_test_png_bytes(), content_type="image/png")
        good_insp = self.client.post(
            reverse("visual-inspections"),
            {"installation_id": inst_id, "image": good_file},
            format="multipart",
        )
        self.assertEqual(good_insp.status_code, status.HTTP_201_CREATED)
        self.assertIn("does not confirm internal electrical faults", good_insp.data["disclaimer"])

        # AI Assistant chat grounded in installation
        chat_resp = self.client.post(
            reverse("assistant-chat"),
            {"message": "How much electricity did I generate this month?", "installation_id": inst_id},
            format="json",
        )
        self.assertEqual(chat_resp.status_code, status.HTTP_201_CREATED)
        self.assertIn("kWh", chat_resp.data["assistant_message"]["content"])

        # Edit installation & recalculate health score
        edit_resp = self.client.patch(
            reverse("installation-detail", args=[inst_id]),
            {"name": "Updated Home Array", "panel_count": 22},
            format="json",
        )
        self.assertEqual(edit_resp.status_code, status.HTTP_200_OK)
        self.assertEqual(edit_resp.data["name"], "Updated Home Array")

        recalc = self.client.post(reverse("solar-health"), {"installation_id": inst_id}, format="json")
        self.assertEqual(recalc.status_code, status.HTTP_201_CREATED)

    def test_empty_customer_dashboard_and_missing_analytics(self):
        dash = self.client.get(reverse("customer-dashboard"))
        self.assertEqual(dash.status_code, status.HTTP_200_OK)
        self.assertFalse(dash.data["has_installation"])
        ana = self.client.get(reverse("solar-analytics"))
        self.assertEqual(ana.status_code, status.HTTP_404_NOT_FOUND)

    def test_gemini_api_key_pool_failover_and_cooldown(self):
        reset_gemini_key_pool_state()
        calls = []

        def fake_post(url, headers=None, json=None, timeout=None, **kwargs):
            # Secret keys must be sent in header, never leaked in URL params
            self.assertNotIn("key=", url)
            self.assertFalse(kwargs.get("params"))
            used_key = (headers or {}).get("x-goog-api-key")
            calls.append(used_key)
            if used_key == "key-expired-1":
                return SimpleNamespace(status_code=403, json=lambda: {"error": {"message": "API key expired"}})
            if used_key == "key-rate-limited-2":
                return SimpleNamespace(status_code=429, json=lambda: {"error": {"message": "Quota exceeded"}})
            return SimpleNamespace(
                status_code=200,
                json=lambda: {
                    "candidates": [
                        {
                            "content": {
                                "parts": [{"text": "Live response from healthy fallback key #3."}]
                            }
                        }
                    ]
                },
            )

        with override_settings(
            GEMINI_API_KEY="key-expired-1",
            GEMINI_API_KEYS=["key-rate-limited-2", "key-healthy-3", "key-expired-1"],
        ), patch.dict(os.environ, {"GEMINI_API_KEY_2": "key-env-4"}):
            keys = get_gemini_api_keys()
            self.assertEqual(keys, ["key-expired-1", "key-rate-limited-2", "key-healthy-3", "key-env-4"])

            with patch("solar.services.gemini_service.requests.post", side_effect=fake_post):
                chat1 = self.client.post(
                    reverse("assistant-chat"),
                    {"message": "Status check?"},
                    format="json",
                )
                self.assertEqual(chat1.status_code, status.HTTP_201_CREATED)
                self.assertIn("healthy fallback key #3", chat1.data["assistant_message"]["content"])
                self.assertEqual(calls, ["key-expired-1", "key-rate-limited-2", "key-healthy-3"])

                # Next call must skip cooled-down keys #1 and #2 and go directly to key #3
                calls.clear()
                chat2 = self.client.post(
                    reverse("assistant-chat"),
                    {"message": "Second check?"},
                    format="json",
                )
                self.assertEqual(chat2.status_code, status.HTTP_201_CREATED)
                self.assertEqual(calls, ["key-healthy-3"])

        reset_gemini_key_pool_state()
