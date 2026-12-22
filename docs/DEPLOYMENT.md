# SolarCare — Render Backend Deployment & Android APK Guide

## Overview

Your mobile APK compiles `EXPO_PUBLIC_API_BASE_URL` into its JavaScript bundle at build time, so **deploy the Django backend on Render first**, note your live HTTPS Render URL, and then **generate the shareable APK** pointing to that URL.

---

## Part 1 — Deploy `solarcare-backend` on Render

Render Blueprint deployment files are included at the repository root:
- [render.yaml](file:///c:/Users/BHAVYA/OneDrive/Pictures/Screenshots/codes/project/Solar%20Care/render.yaml)
- [solarcare-backend/build.sh](file:///c:/Users/BHAVYA/OneDrive/Pictures/Screenshots/codes/project/Solar%20Care/solarcare-backend/build.sh)

### 1. Push the project to GitHub
If initializing Git at the root `Solar Care` folder, note that `solarcare-mobile` contains a starter template `.git` folder—remove `solarcare-mobile/.git` before committing from the root so GitHub uploads the entire mobile and backend tree cleanly.

### 2. Create the Render Service
1. Sign in to [Render](https://dashboard.render.com).
2. Click **New + -> Blueprint** (or **Web Service**) and connect your GitHub repository.
3. Render reads [render.yaml](file:///c:/Users/BHAVYA/OneDrive/Pictures/Screenshots/codes/project/Solar%20Care/render.yaml):
   - **Root Directory:** `solarcare-backend`
   - **Build Command:** `bash build.sh`
   - **Start Command:** runs pending Django migrations, seeds sample catalog/demo accounts if the database is empty, and starts Gunicorn with 120s worker timeout.
   - **Health Check:** `/api/v1/health/`

### 3. Configure Environment Variables in Render
| Variable | Purpose |
| --- | --- |
| `DATABASE_URL` | Supabase PostgreSQL connection string (`?sslmode=require` / pooling URI). Recommended for persistent production storage. |
| `SUPABASE_URL` | Your Supabase project URL (`https://<ref>.supabase.co`). |
| `SUPABASE_ANON_KEY` | Supabase public anon key. |
| `SUPABASE_SERVICE_ROLE_KEY` | Server-side key for Supabase Storage photo uploads (persistent across Render container restarts). |
| `SUPABASE_JWT_SECRET` | Supabase JWT secret (if using HS256; JWKS `RS256`/`ES256` uses `SUPABASE_URL`). |
| `GEMINI_API_KEY` | Primary server-side Google Gemini API key (or comma-separated keys) for visual diagnostics & assistant chat. Keep secrets in Render only—never commit them to GitHub. |
| `GEMINI_API_KEYS` | Optional comma-separated fallback queue of backup Gemini API keys (`key2,key3,...`). You can also define `GEMINI_API_KEY_1`..`GEMINI_API_KEY_20`. |
| `ALLOW_DEMO_AUTH` | Set to `True` only while Supabase keys are left blank so seeded demo accounts work cleanly; automatically overridden whenever `SUPABASE_URL` or `SUPABASE_JWT_SECRET` is configured. |

### 4. Configure Supabase Auth Redirect URLs (Required for Verification Emails)
By default, Supabase redirects signup confirmation and password reset links to `http://localhost:3000`. Update **Supabase Dashboard -> Authentication -> URL Configuration**:
- **Site URL:** `https://<your-service>.onrender.com`
- **Redirect URLs:** add both:
  - `solarcare://**`
  - `https://<your-service>.onrender.com/**`

### 5. Verify Render Deployment
Open your assigned Render URL in a browser:
- `https://<your-service>.onrender.com/` — renders the SolarCare API status portal (or JSON via `?format=json`).
- `https://<your-service>.onrender.com/api/v1/health/` — confirms database, auth mode, and Gemini configuration.

---

## Part 2 — Build & Export a Shareable Android `.apk`

### Option A: Local Release APK Script (Windows, Ready Now)
Run inside `solarcare-mobile/` using your live Render URL (building in `D:\s` avoids Windows `ninja` 260-character path limits and OneDrive sync locks):

```powershell
cd solarcare-mobile
.\scripts\build-android-apk.ps1 -ApiBaseUrl "https://<your-service>.onrender.com/api/v1"
```

If you also configured Supabase Auth on Render, pass the public client keys:
```powershell
.\scripts\build-android-apk.ps1 `
  -ApiBaseUrl "https://<your-service>.onrender.com/api/v1" `
  -SupabaseUrl "https://<your-project>.supabase.co" `
  -SupabaseAnonKey "<your-supabase-anon-key>"
```

The script outputs an installable APK at:
`solarcare-mobile/releases/SolarCare.apk`

Transfer `SolarCare.apk` to any Android phone (USB, Google Drive, WhatsApp/Telegram file transfer) and tap to install (**Allow install from unknown apps** if prompted by Android).

> Note: Locally built release APKs use Android's debug signing key by default (`android/app/build.gradle`), which works directly for sideloading and sharing. For Google Play Store distribution, use a dedicated release keystore or EAS Build (`eas build --platform android --profile production`).

### Option B: Cloud APK via Expo EAS Build
```powershell
npm install -g eas-cli
eas login
cd solarcare-mobile
# Set EXPO_PUBLIC_API_BASE_URL in EAS secrets or .env
eas build --platform android --profile preview
```
