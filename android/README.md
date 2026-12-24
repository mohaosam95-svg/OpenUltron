# OpenSky Android companion

This is the native Android companion for the OpenSky platform. It provides the mobile voice interface, camera vision, consent-based screen sharing, Accessibility-backed phone actions, and a selected workspace.

The app uses the connected OpenSky/OpenUltron cloud runtime. It does not download or fall back to Gemma, Ollama, or another offline model.

## Build

From the repository root:

```bash
cd frontend
npm ci
npm run build:tauri
cd ../android
../frontend/node_modules/.bin/tauri android build --apk --target aarch64
```

The Android application id is `com.opensky.mobile`, so it installs as OpenSky Mobile rather than updating an older Ultron package. The GitHub Actions workflow `Android app validation` builds debug and release APKs, runs frontend tests, Android lint, and Android unit tests. The artifact is named `opensky-android-apks`.

## Android permissions

- Screen sharing uses Android MediaProjection and requires the system consent dialog for each new capture session.
- Phone gestures and text entry require the user to enable the OpenSky Accessibility service.
- Screen capture is stopped when the user stops sharing or the service is revoked.
- Password fields are masked by the Accessibility service; credentials and one-time codes must not be captured.
- Workspace access is limited to the folder selected by the user. Writes remain disabled until explicitly enabled.

This companion is not a full Electron desktop build. Desktop repository editing and local command execution remain in the OpenSky desktop Programmer mode or on a paired workstation.
