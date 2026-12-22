# SolarCare — Android Build & Run Guide

## 1. Prerequisites
- Node.js 20+ (tested on Node v24)
- Python 3.11+ (tested on Python 3.13)
- Android Studio with Android Emulator (API 33+) or a physical Android device with USB Debugging enabled
- EAS CLI (`npm install -g eas-cli`) for cloud APK/AAB builds

---

## 2. Running the Django Backend
```powershell
cd solarcare-backend
copy .env.example .env
.\.venv\Scripts\python.exe manage.py migrate
.\.venv\Scripts\python.exe manage.py seed_solarcare
.\.venv\Scripts\python.exe manage.py runserver 0.0.0.0:8000
```
- **Android Emulator** reaches host port `8000` at `http://10.0.2.2:8000/api/v1`.
- **Physical Android Device** on the same Wi-Fi network reaches `http://<your-pc-lan-ip>:8000/api/v1`.

---

## 3. Configuring the Mobile App
```powershell
cd solarcare-mobile
copy .env.example .env
npm install
```
Edit `solarcare-mobile/.env`:
- `EXPO_PUBLIC_API_BASE_URL=http://10.0.2.2:8000/api/v1` (emulator)
- `EXPO_PUBLIC_SUPABASE_URL=` (optional until Supabase project is linked)
- `EXPO_PUBLIC_SUPABASE_ANON_KEY=` (optional until Supabase project is linked)

---

## 4. Running on Android Emulator / Development Build
```powershell
cd solarcare-mobile
npx expo start --android
```
For full native camera, notifications, SQLite, and secure storage in a custom development build:
```powershell
npx expo prebuild --platform android
npx expo run:android
```

---

## 5. Building Installable APK / AAB with EAS Build
1. Log in to Expo: `eas login`
2. Configure project: `eas build:configure`
3. Build Android APK (preview/testing):
   ```powershell
   eas build --platform android --profile preview
   ```
4. Build Android App Bundle (AAB for Google Play):
   ```powershell
   eas build --platform android --profile production
   ```
