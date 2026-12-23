# SolarCare — Backend Integration Specification

**Backend Stack:** Python 3.13, Django 5.1, Django REST Framework 3.16, Supabase Auth (JWT + JWKS), Supabase PostgreSQL (`DATABASE_URL` with local SQLite fallback), Supabase Storage (with local `MEDIA_ROOT` fallback), Google Gemini REST API (server-side only).  
**Base URL:**
- Android Emulator: `http://10.0.2.2:8000/api/v1`
- Local Web / Physical Device (LAN): `http://<host-ip>:8000/api/v1`

---

## 1. Authentication & Security Headers

Every protected endpoint requires:
```http
Authorization: Bearer <access_token>
Content-Type: application/json
```
*(For multipart image uploads, use `Content-Type: multipart/form-data`.)*

### Token Verification (`core.authentication.SupabaseJWTAuthentication`)
1. **Supabase Asymmetric JWT (`RS256` / `ES256`):** Verified against `${SUPABASE_URL}/auth/v1/.well-known/jwks.json`.
2. **Supabase Symmetric JWT (`HS256`):** Verified against `SUPABASE_JWT_SECRET`.
3. **Local Development Fallback (`DEBUG=True` and `SUPABASE_JWT_SECRET` unset):** Signed HS256 JWTs issued by `/api/v1/auth/dev/register/` and `/api/v1/auth/dev/login/` with `iss="solarcare-local-dev"` and `aud="solarcare-mobile"`.

### Authoritative Role Enforcement
- Roles: `CUSTOMER` | `TECHNICIAN`
- Technician Verification States: `PENDING` | `VERIFIED` | `REJECTED`
- Client-supplied role overrides after onboarding are ignored.
- Unverified technicians (`PENDING` or `REJECTED`) receive `403 Forbidden` on `/api/v1/technician/requests/`, `/api/v1/technician/jobs/`, and all job mutation endpoints.

---

## 2. API Endpoints

### Public / Health & Auth
| Method | Endpoint | Auth | Description |
| --- | --- | --- | --- |
| `GET` | `/` & `/api/v1/` | Public | HTML status portal for browsers / JSON API index (`?format=json` or `Accept: application/json`) |
| `GET/HEAD` | `/health/` | Public | Ultra-lightweight JSON liveness probe (`{"status": "ok"}`, zero DB queries) for UptimeRobot |
| `GET` | `/api/v1/health/` | Public | Service status & auth/Gemini mode flags |
| `POST` | `/api/v1/auth/register/` | Public | Create email-confirmed customer/technician account and return immediate active session |
| `POST` | `/api/v1/auth/dev/register/` | Public (Dev only) | Register customer or technician (when Supabase keys unset) |
| `POST` | `/api/v1/auth/dev/login/` | Public (Dev only) | Login and receive signed JWT (when Supabase keys unset) |
| `GET` | `/api/v1/auth/me/` | Authenticated | Fetch authoritative `UserProfile` & `TechnicianProfile` |
| `PATCH` | `/api/v1/auth/me/` | Authenticated | Update personal profile fields (`full_name`, `phone`, `city`, `state`, `avatar_url`) |
| `POST` | `/api/v1/auth/onboarding/` | Authenticated | Complete initial profile & technician metadata |
| `GET/PATCH` | `/api/v1/auth/technician-profile/` | `TECHNICIAN` | View or update technician skills, experience, bio, availability |

### Customer: Installations, Dashboard, Analytics & Health
| Method | Endpoint | Permission | Description |
| --- | --- | --- | --- |
| `GET` | `/api/v1/dashboard/` | `CUSTOMER` | Aggregated home dashboard KPIs, active installation, health, bookings, alerts |
| `GET/POST` | `/api/v1/installations/` | `CUSTOMER` | List or register solar installations (`capacity_kw`, panel/inverter specs) |
| `GET/PATCH/DELETE` | `/api/v1/installations/{id}/` | `CUSTOMER` (owner) | View, edit, or delete installation |
| `POST` | `/api/v1/installations/{id}/select/` | `CUSTOMER` (owner) | Set active installation |
| `GET` | `/api/v1/analytics/?period=day\|week\|month\|year&installation_id=` | `CUSTOMER` | Generation KPIs, expected vs actual series, weather, maintenance gain comparison |
| `GET/POST` | `/api/v1/health-score/?installation_id=` | `CUSTOMER` | Latest backend-calculated Solar Health Score (0–100) + history (`POST` recalculates) |

### Customer: AI Diagnostics & Assistant
| Method | Endpoint | Permission | Description |
| --- | --- | --- | --- |
| `GET/POST` | `/api/v1/diagnostics/inspections/` | `CUSTOMER` | List visual inspections or upload panel photo (`multipart/form-data`: `installation_id`, `image`) for Gemini analysis |
| `GET/POST` | `/api/v1/assistant/chat/` | `CUSTOMER` | List conversations or send message (`{ message, installation_id, conversation_id }`) |

### Marketplace, Bookings & Maintenance Passport
| Method | Endpoint | Permission | Description |
| --- | --- | --- | --- |
| `GET` | `/api/v1/services/` | Public | List active solar maintenance packages |
| `GET` | `/api/v1/technicians/` | Authenticated | List **verified & available** technicians only |
| `GET/POST` | `/api/v1/bookings/` | `CUSTOMER` | List customer bookings or create a booking (duplicate slot returns `409 Conflict`) |
| `GET` | `/api/v1/bookings/{id}/` | Owner or Assigned/Eligible Tech | Detailed booking tracking & timeline events |
| `POST` | `/api/v1/bookings/{id}/cancel/` | `CUSTOMER` (owner) | Cancel `PENDING` or `ACCEPTED` booking |
| `POST` | `/api/v1/bookings/{id}/confirm/` | `CUSTOMER` (owner) | Confirm completed service report |
| `GET` | `/api/v1/installations/{id}/passport/` | `CUSTOMER` (owner) | Installation Maintenance Passport (completed services, photos, reports) |

### Technician Workflows
| Method | Endpoint | Permission | Description |
| --- | --- | --- | --- |
| `GET` | `/api/v1/technician/dashboard/` | `TECHNICIAN` | Verification state + job counts + recent activity |
| `GET` | `/api/v1/technician/requests/` | `VERIFIED` Tech | Incoming `PENDING` requests |
| `GET` | `/api/v1/technician/jobs/?status=` | `VERIFIED` Tech | Technician's accepted, in-progress, or completed jobs |
| `POST` | `/api/v1/technician/jobs/{id}/accept/` | `VERIFIED` Tech | Atomically accept request (prevents double acceptance & time-slot conflicts) |
| `POST` | `/api/v1/technician/jobs/{id}/reject/` | `VERIFIED` Tech | Reject directly assigned `PENDING` request |
| `POST` | `/api/v1/technician/jobs/{id}/start/` | Assigned Tech | Transition `ACCEPTED` -> `IN_PROGRESS` |
| `PATCH` | `/api/v1/technician/jobs/{id}/checklist/` | Assigned Tech | Save safety & inspection checklist items |
| `POST` | `/api/v1/technician/jobs/{id}/photos/` | Assigned Tech | Upload `BEFORE` / `AFTER` / `DIAGNOSTIC` photo (`multipart/form-data`) |
| `POST` | `/api/v1/technician/jobs/{id}/complete/` | Assigned Tech | Submit observations/recommendations & complete job (`IN_PROGRESS` -> `COMPLETED`) |

### Notifications & Push Tokens
| Method | Endpoint | Permission | Description |
| --- | --- | --- | --- |
| `GET` | `/api/v1/notifications/` | Authenticated | List user notifications |
| `POST` | `/api/v1/notifications/read-all/` | Authenticated | Mark all notifications read |
| `POST` | `/api/v1/notifications/{id}/read/` | Authenticated | Mark notification read |
| `POST` | `/api/v1/notifications/push-token/` | Authenticated | Register Expo push token |

---

## 3. File Upload Requirements
- Accepted formats: `JPEG`, `PNG`, `WEBP` (verified server-side via Pillow image decoding).
- Max file size: `10 MB`.
- Stored in Supabase Storage bucket (`SUPABASE_STORAGE_BUCKET`) when `SUPABASE_URL` & `SUPABASE_SERVICE_ROLE_KEY` are configured; otherwise stored in local `MEDIA_ROOT` during development.

---

## 4. Known Limitations / Honest Telemetry & AI Notes
1. **Simulated Telemetry Baseline:** Until live inverter hardware/IoT webhooks are connected, generation readings are deterministic simulated baselines (`is_simulated: true`), explicitly labeled across API responses and mobile UI.
2. **Gemini API Key:** When `GEMINI_API_KEY` is unset on the backend, AI Visual Inspection and AI Assistant fall back to clearly labeled deterministic backend responses (`ai_provider: "heuristic_fallback"`).
3. **Technician Earnings:** Per project requirements, no fabricated payout/financial ledger is invented on technician profiles; technicians track completed jobs and ratings.
