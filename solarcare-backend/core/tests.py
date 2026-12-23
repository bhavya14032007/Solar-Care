"""Tests for Supabase/local JWT authentication, role enforcement, and notifications."""

from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import patch
from cryptography.hazmat.primitives.asymmetric import ec
import jwt
from django.conf import settings
from django.contrib.auth import get_user_model
from django.test import override_settings
from django.urls import reverse
from rest_framework import status
from rest_framework.test import APITestCase

from core.models import TechnicianProfile, UserProfile, UserRole, VerificationStatus

User = get_user_model()


@override_settings(DEBUG=True, SUPABASE_URL="", SUPABASE_JWT_SECRET="")
class AuthenticationAndRoleTests(APITestCase):
    def test_root_endpoint_serves_json_and_browser_html(self):
        json_resp = self.client.get(reverse("api-root"))
        self.assertEqual(json_resp.status_code, status.HTTP_200_OK)
        payload = json_resp.json()
        self.assertEqual(payload["status"], "ok")
        self.assertEqual(payload["api_base"], "/api/v1/")
        self.assertIn("health", payload["endpoints"])
        self.assertEqual(payload["endpoints"]["services"], "/api/v1/services/")

        v1_resp = self.client.get(reverse("api-v1-root"))
        self.assertEqual(v1_resp.status_code, status.HTTP_200_OK)

        html_resp = self.client.get(reverse("api-root"), HTTP_ACCEPT="text/html")
        self.assertEqual(html_resp.status_code, status.HTTP_200_OK)
        self.assertIn("SolarCare API Backend", html_resp.content.decode("utf-8"))

    def test_health_endpoint_is_public(self):
        resp = self.client.get(reverse("health-check"))
        self.assertEqual(resp.status_code, status.HTTP_200_OK)
        self.assertEqual(resp.data["status"], "ok")

    def test_root_uptime_health_endpoint_get_and_head_without_auth(self):
        with self.assertNumQueries(0):
            get_resp = self.client.get(reverse("root-health"))
        self.assertEqual(get_resp.status_code, status.HTTP_200_OK)
        self.assertEqual(get_resp.json(), {"status": "ok"})

        with self.assertNumQueries(0):
            head_resp = self.client.head(reverse("root-health"))
        self.assertEqual(head_resp.status_code, status.HTTP_200_OK)

        noslash_resp = self.client.get("/health")
        self.assertEqual(noslash_resp.status_code, status.HTTP_200_OK)
        self.assertEqual(noslash_resp.json(), {"status": "ok"})

    def test_dev_register_login_and_role_isolation(self):
        reg_resp = self.client.post(
            reverse("auth-dev-register"),
            {
                "email": "cust1@example.com",
                "password": "Password123!",
                "full_name": "Aarav Patel",
                "role": "CUSTOMER",
            },
            format="json",
        )
        self.assertEqual(reg_resp.status_code, status.HTTP_201_CREATED)
        token = reg_resp.data["access_token"]

        self.client.credentials(HTTP_AUTHORIZATION=f"Bearer {token}")
        me_resp = self.client.get(reverse("auth-me"))
        self.assertEqual(me_resp.status_code, status.HTTP_200_OK)
        self.assertEqual(me_resp.data["role"], "CUSTOMER")

        # Customer must be rejected from technician endpoints
        tech_dash = self.client.get(reverse("technician-dashboard"))
        self.assertEqual(tech_dash.status_code, status.HTTP_403_FORBIDDEN)

    def test_unverified_technician_cannot_access_requests(self):
        reg_resp = self.client.post(
            reverse("auth-dev-register"),
            {
                "email": "tech1@example.com",
                "password": "Password123!",
                "full_name": "Vikram Rao",
                "role": "TECHNICIAN",
            },
            format="json",
        )
        self.assertEqual(reg_resp.status_code, status.HTTP_201_CREATED)
        self.assertEqual(
            reg_resp.data["profile"]["technician_profile"]["verification_status"],
            VerificationStatus.PENDING,
        )

        self.client.credentials(HTTP_AUTHORIZATION=f"Bearer {reg_resp.data['access_token']}")
        dash_resp = self.client.get(reverse("technician-dashboard"))
        self.assertEqual(dash_resp.status_code, status.HTTP_200_OK)
        self.assertFalse(dash_resp.data["is_verified"])

        req_resp = self.client.get(reverse("technician-requests"))
        self.assertEqual(req_resp.status_code, status.HTTP_403_FORBIDDEN)

    def test_expired_jwt_is_rejected(self):
        expired_payload = {
            "iss": "solarcare-local-dev",
            "aud": "solarcare-mobile",
            "sub": "expired-uid",
            "email": "expired@example.com",
            "exp": int((datetime.now(tz=timezone.utc) - timedelta(minutes=5)).timestamp()),
        }
        token = jwt.encode(expired_payload, settings.SECRET_KEY, algorithm="HS256")
        self.client.credentials(HTTP_AUTHORIZATION=f"Bearer {token}")
        resp = self.client.get(reverse("auth-me"))
        self.assertEqual(resp.status_code, status.HTTP_401_UNAUTHORIZED)

    @override_settings(SUPABASE_JWT_SECRET="test-supabase-hs256-secret-32bytes!", DEBUG=False)
    def test_supabase_hs256_jwt_authenticates_and_creates_profile(self):
        payload = {
            "sub": "supa-uuid-12345",
            "email": "supa.user@example.com",
            "user_metadata": {"full_name": "Supabase User", "requested_role": "CUSTOMER"},
            "exp": int((datetime.now(tz=timezone.utc) + timedelta(minutes=10)).timestamp()),
        }
        token = jwt.encode(payload, "test-supabase-hs256-secret-32bytes!", algorithm="HS256")
        self.client.credentials(HTTP_AUTHORIZATION=f"Bearer {token}")
        resp = self.client.get(reverse("auth-me"))
        self.assertEqual(resp.status_code, status.HTTP_200_OK)
        self.assertEqual(resp.data["supabase_uid"], "supa-uuid-12345")
        self.assertEqual(resp.data["role"], "CUSTOMER")

    def test_notifications_and_technician_profile_update(self):
        tech_reg = self.client.post(
            reverse("auth-dev-register"),
            {
                "email": "tech.notif@example.com",
                "password": "Password123!",
                "full_name": "Kiran Mehta",
                "role": "TECHNICIAN",
            },
            format="json",
        )
        self.client.credentials(HTTP_AUTHORIZATION=f"Bearer {tech_reg.data['access_token']}")
        patch_resp = self.client.patch(
            reverse("auth-tech-profile"),
            {"experience_years": 7, "is_available": False},
            format="json",
        )
        self.assertEqual(patch_resp.status_code, status.HTTP_200_OK)
        self.assertEqual(patch_resp.data["experience_years"], 7)
        self.assertFalse(patch_resp.data["is_available"])

        notif_resp = self.client.get(reverse("notification-list"))
        self.assertEqual(notif_resp.status_code, status.HTTP_200_OK)
        read_all = self.client.post(reverse("notification-read-all"))
        self.assertEqual(read_all.status_code, status.HTTP_200_OK)

    @override_settings(DEBUG=False, ALLOW_DEMO_AUTH=True, SUPABASE_URL="", SUPABASE_JWT_SECRET="")
    def test_allow_demo_auth_works_when_debug_false_and_supabase_unset(self):
        reg = self.client.post(
            reverse("auth-dev-register"),
            {
                "email": "render.demo@example.com",
                "password": "Password123!",
                "full_name": "Render Demo",
                "role": "CUSTOMER",
            },
            format="json",
        )
        self.assertEqual(reg.status_code, status.HTTP_201_CREATED)
        self.client.credentials(HTTP_AUTHORIZATION=f"Bearer {reg.data['access_token']}")
        me = self.client.get(reverse("auth-me"))
        self.assertEqual(me.status_code, status.HTTP_200_OK)

    @override_settings(SUPABASE_URL="https://example.supabase.co", SUPABASE_JWT_SECRET="", DEBUG=False)
    def test_supabase_es256_jwks_with_iat_clock_skew(self):
        priv_key = ec.generate_private_key(ec.SECP256R1())
        now_ts = int(datetime.now(tz=timezone.utc).timestamp())
        payload = {
            "sub": "es256-user-uuid",
            "email": "es256.user@example.com",
            "user_metadata": {"full_name": "ES256 User", "requested_role": "CUSTOMER"},
            "iat": now_ts + 5,
            "exp": now_ts + 600,
        }
        token = jwt.encode(payload, priv_key, algorithm="ES256", headers={"kid": "test-kid"})
        fake_client = SimpleNamespace(
            get_signing_key_from_jwt=lambda _tok: SimpleNamespace(key=priv_key.public_key())
        )
        with patch("core.authentication._get_jwks_client", return_value=fake_client):
            self.client.credentials(HTTP_AUTHORIZATION=f"Bearer {token}")
            resp = self.client.get(reverse("auth-me"))
        self.assertEqual(resp.status_code, status.HTTP_200_OK)
        self.assertEqual(resp.data["supabase_uid"], "es256-user-uuid")
        self.assertEqual(resp.data["role"], "CUSTOMER")


def _fake_http_response(status_code: int, payload: dict):
    return SimpleNamespace(
        status_code=status_code,
        text="",
        json=lambda: payload,
    )


class SupabaseAutoConfirmRegistrationTests(APITestCase):
    @override_settings(
        SUPABASE_URL="https://example.supabase.co",
        SUPABASE_SERVICE_ROLE_KEY="srv-role-secret",
        SUPABASE_ANON_KEY="anon-key",
        DEBUG=False,
    )
    def test_register_customer_auto_confirms_and_returns_session(self):
        captured_calls = []

        def fake_post(url, **kwargs):
            captured_calls.append((url, kwargs))
            if url.endswith("/auth/v1/admin/users"):
                return _fake_http_response(
                    201,
                    {"id": "supa-auto-cust-1", "email": "new.cust@example.com"},
                )
            if "/auth/v1/token" in url:
                return _fake_http_response(
                    200,
                    {"access_token": "live-jwt-access", "refresh_token": "live-jwt-refresh"},
                )
            raise AssertionError(f"Unexpected POST url: {url}")

        with patch("core.views.requests.post", side_effect=fake_post):
            resp = self.client.post(
                reverse("auth-register"),
                {
                    "email": "New.Cust@example.com",
                    "password": "Password123!",
                    "full_name": "Rohan Kulkarni",
                    "role": "CUSTOMER",
                    "city": "Pune",
                    "state": "Maharashtra",
                },
                format="json",
            )

        self.assertEqual(resp.status_code, status.HTTP_201_CREATED)
        self.assertTrue(resp.data["email_confirmed"])
        self.assertEqual(resp.data["access_token"], "live-jwt-access")
        self.assertEqual(resp.data["refresh_token"], "live-jwt-refresh")
        self.assertEqual(resp.data["profile"]["role"], UserRole.CUSTOMER)
        self.assertTrue(resp.data["profile"]["onboarding_completed"])

        admin_payload = captured_calls[0][1]["json"]
        self.assertTrue(admin_payload["email_confirm"])
        self.assertEqual(admin_payload["email"], "new.cust@example.com")

    @override_settings(
        SUPABASE_URL="https://example.supabase.co",
        SUPABASE_SERVICE_ROLE_KEY="srv-role-secret",
        SUPABASE_ANON_KEY="anon-key",
        DEBUG=False,
    )
    def test_register_technician_starts_pending_even_when_auto_confirmed(self):
        def fake_post(url, **kwargs):
            if url.endswith("/auth/v1/admin/users"):
                return _fake_http_response(201, {"id": "supa-auto-tech-1"})
            return _fake_http_response(
                200,
                {"access_token": "tech-jwt-access", "refresh_token": "tech-jwt-refresh"},
            )

        with patch("core.views.requests.post", side_effect=fake_post):
            resp = self.client.post(
                reverse("auth-register"),
                {
                    "email": "new.tech@example.com",
                    "password": "Password123!",
                    "full_name": "Suresh Kale",
                    "role": "TECHNICIAN",
                    "experience_years": 6,
                    "skills": ["Panel Cleaning"],
                    "service_area": "Pune West",
                },
                format="json",
            )

        self.assertEqual(resp.status_code, status.HTTP_201_CREATED)
        self.assertEqual(resp.data["profile"]["role"], UserRole.TECHNICIAN)
        self.assertEqual(
            resp.data["profile"]["technician_profile"]["verification_status"],
            VerificationStatus.PENDING,
        )

    @override_settings(
        SUPABASE_URL="https://example.supabase.co",
        SUPABASE_SERVICE_ROLE_KEY="srv-role-secret",
        DEBUG=False,
    )
    def test_register_duplicate_email_in_supabase_rejected(self):
        with patch(
            "core.views.requests.post",
            return_value=_fake_http_response(
                422,
                {"code": "email_exists", "msg": "A user with this email address has already been registered"},
            ),
        ):
            resp = self.client.post(
                reverse("auth-register"),
                {
                    "email": "existing@example.com",
                    "password": "Password123!",
                    "full_name": "Existing User",
                    "role": "CUSTOMER",
                },
                format="json",
            )

        self.assertEqual(resp.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn("already exists", resp.data["detail"].lower())
        self.assertFalse(User.objects.filter(email="existing@example.com").exists())

    @override_settings(
        SUPABASE_URL="https://example.supabase.co",
        SUPABASE_SERVICE_ROLE_KEY="",
        DEBUG=False,
    )
    def test_register_without_service_role_key_returns_503_for_clean_fallback(self):
        resp = self.client.post(
            reverse("auth-register"),
            {
                "email": "fallback@example.com",
                "password": "Password123!",
                "full_name": "Fallback User",
                "role": "CUSTOMER",
            },
            format="json",
        )
        self.assertEqual(resp.status_code, status.HTTP_503_SERVICE_UNAVAILABLE)

    @override_settings(
        SUPABASE_URL="https://example.supabase.co",
        SUPABASE_SERVICE_ROLE_KEY="srv-role-secret",
        DEBUG=False,
    )
    def test_register_cleans_up_supabase_user_if_local_db_save_fails(self):
        with (
            patch(
                "core.views.requests.post",
                return_value=_fake_http_response(201, {"id": "supa-rollback-uid"}),
            ),
            patch("core.views._provision_user_profile", side_effect=RuntimeError("db failure")),
            patch("core.views.requests.delete") as mock_delete,
        ):
            with self.assertRaises(RuntimeError):
                self.client.post(
                    reverse("auth-register"),
                    {
                        "email": "rollback@example.com",
                        "password": "Password123!",
                        "full_name": "Rollback User",
                        "role": "CUSTOMER",
                    },
                    format="json",
                )
        mock_delete.assert_called_once()
        self.assertIn("supa-rollback-uid", mock_delete.call_args.args[0])
