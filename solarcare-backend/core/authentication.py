"""Supabase JWT authentication for Django REST Framework."""

from functools import lru_cache
from typing import Any, Optional, Tuple
import jwt
from jwt import PyJWKClient, PyJWKClientConnectionError, PyJWKClientError
from django.conf import settings
from django.contrib.auth import get_user_model
from django.db import transaction
from rest_framework import authentication, exceptions

from core.models import TechnicianProfile, UserProfile, UserRole

User = get_user_model()


@lru_cache(maxsize=4)
def _get_jwks_client(jwks_url: str, anon_key: str = "") -> PyJWKClient:
    headers = {
        "Accept": "application/json",
        "User-Agent": "SolarCare-API/1.0",
    }
    if anon_key:
        headers["apikey"] = anon_key
    return PyJWKClient(jwks_url, cache_keys=True, headers=headers, timeout=15)


def is_local_dev_auth_enabled() -> bool:
    """Enable local signed dev JWTs only when Supabase Auth is not yet configured."""
    return bool(
        (settings.DEBUG or getattr(settings, "ALLOW_DEMO_AUTH", False))
        and not settings.SUPABASE_JWT_SECRET
        and not settings.SUPABASE_URL
    )


def decode_supabase_or_local_jwt(token: str) -> dict[str, Any]:
    """Decode and cryptographically verify a Supabase JWT (or local dev JWT)."""
    try:
        header = jwt.get_unverified_header(token)
    except jwt.InvalidTokenError as exc:
        raise exceptions.AuthenticationFailed("Invalid authentication token header.") from exc

    alg = header.get("alg", "")

    # 1. Supabase asymmetric JWT (RS256 / ES256) via JWKS when SUPABASE_URL is configured
    if settings.SUPABASE_URL and alg in ("RS256", "ES256"):
        jwks_url = f"{settings.SUPABASE_URL}/auth/v1/.well-known/jwks.json"
        try:
            signing_key = _get_jwks_client(
                jwks_url, getattr(settings, "SUPABASE_ANON_KEY", "")
            ).get_signing_key_from_jwt(token)
            return jwt.decode(
                token,
                signing_key.key,
                algorithms=["RS256", "ES256"],
                leeway=60,
                options={"verify_aud": False},
            )
        except jwt.ExpiredSignatureError as exc:
            raise exceptions.AuthenticationFailed("Session token has expired.") from exc
        except PyJWKClientConnectionError as exc:
            raise exceptions.AuthenticationFailed(
                "Unable to reach Supabase JWKS endpoint. Verify SUPABASE_URL on backend."
            ) from exc
        except PyJWKClientError as exc:
            raise exceptions.AuthenticationFailed(
                "Supabase signing key mismatch. Verify SUPABASE_URL matches mobile app."
            ) from exc
        except jwt.PyJWTError as exc:
            raise exceptions.AuthenticationFailed("Invalid Supabase JWKS token.") from exc

    # 2. Supabase legacy symmetric JWT (HS256) with SUPABASE_JWT_SECRET
    if settings.SUPABASE_JWT_SECRET and alg == "HS256":
        try:
            return jwt.decode(
                token,
                settings.SUPABASE_JWT_SECRET,
                algorithms=["HS256"],
                leeway=60,
                options={"verify_aud": False},
            )
        except jwt.ExpiredSignatureError as exc:
            raise exceptions.AuthenticationFailed("Session token has expired.") from exc
        except jwt.PyJWTError as exc:
            raise exceptions.AuthenticationFailed("Invalid Supabase JWT signature.") from exc

    # 3. Local dev/test signed HS256 JWT (only when Supabase secret/URL are not configured)
    if is_local_dev_auth_enabled() and alg == "HS256":
        try:
            payload = jwt.decode(
                token,
                settings.SECRET_KEY,
                algorithms=["HS256"],
                audience="solarcare-mobile",
                leeway=60,
            )
            if payload.get("iss") != "solarcare-local-dev":
                raise exceptions.AuthenticationFailed("Invalid local token issuer.")
            return payload
        except jwt.ExpiredSignatureError as exc:
            raise exceptions.AuthenticationFailed("Session token has expired.") from exc
        except jwt.PyJWTError as exc:
            raise exceptions.AuthenticationFailed("Invalid local authentication token.") from exc

    raise exceptions.AuthenticationFailed(
        "Authentication backend is not configured for this token algorithm."
    )


class SupabaseJWTAuthentication(authentication.BaseAuthentication):
    """Authenticate requests using Bearer JWT issued by Supabase Auth (or local dev auth)."""

    keyword = "Bearer"

    def authenticate_header(self, request) -> str:
        return f'{self.keyword} realm="solarcare-api"'

    def authenticate(self, request) -> Optional[Tuple[Any, dict[str, Any]]]:
        auth_header = authentication.get_authorization_header(request).decode("utf-8")
        if not auth_header:
            return None

        parts = auth_header.split()
        if len(parts) != 2 or parts[0] != self.keyword:
            raise exceptions.AuthenticationFailed("Authorization header must use Bearer token.")

        token = parts[1]
        payload = decode_supabase_or_local_jwt(token)

        sub = payload.get("sub")
        email = (payload.get("email") or "").strip().lower()
        if not sub:
            raise exceptions.AuthenticationFailed("Token missing subject claim.")

        user = self._resolve_or_create_user(sub=str(sub), email=email, payload=payload)
        return (user, payload)

    @transaction.atomic
    def _resolve_or_create_user(self, sub: str, email: str, payload: dict[str, Any]):
        profile = UserProfile.objects.select_related("user").filter(supabase_uid=sub).first()
        if profile:
            if not profile.user.is_active:
                raise exceptions.AuthenticationFailed("User account is disabled.")
            return profile.user

        # Fallback match by email for pre-seeded or local users
        user = None
        if email:
            user = User.objects.filter(email__iexact=email).first()
        if not user:
            username = f"sc_{sub[:24]}"
            if User.objects.filter(username=username).exists():
                username = f"sc_{sub[:18]}_{User.objects.count() + 1}"
            user = User.objects.create_user(
                username=username,
                email=email or f"{username}@solarcare.local",
            )
            user.set_unusable_password()
            user.save()

        user_meta = payload.get("user_metadata") or {}
        requested_role = str(user_meta.get("requested_role", UserRole.CUSTOMER)).upper()
        # Only allow CUSTOMER or TECHNICIAN on initial account provisioning;
        # technicians always start PENDING until verified by backend admins.
        assigned_role = (
            UserRole.TECHNICIAN
            if requested_role == UserRole.TECHNICIAN
            else UserRole.CUSTOMER
        )

        profile, _ = UserProfile.objects.get_or_create(
            user=user,
            defaults={
                "supabase_uid": sub,
                "full_name": str(user_meta.get("full_name", "")).strip(),
                "phone": str(user_meta.get("phone", "")).strip(),
                "city": str(user_meta.get("city", "Pune")).strip() or "Pune",
                "state": str(user_meta.get("state", "Maharashtra")).strip() or "Maharashtra",
                "role": assigned_role,
            },
        )
        if not profile.supabase_uid:
            profile.supabase_uid = sub
            profile.save(update_fields=["supabase_uid"])

        if profile.role == UserRole.TECHNICIAN:
            TechnicianProfile.objects.get_or_create(profile=profile)

        return user
