# OpenSky Android companion and native phone agent

## Product boundary

- OpenSky desktop remains the desktop client and Programmer mode.
- The native Android companion is the OpenSky-branded app in `android/`, package
  `com.opensky.mobile`. It is not an Electron build.
- The Phone MCP app/server remains a separate remote MCP bridge used by OpenSky
  desktop. The native companion and Phone MCP complement each other; neither
  silently replaces the other.
- Android inference uses connected cloud providers only. Do not download,
  select, warm or silently fall back to Gemma, Ollama or another offline model.
- Full desktop repository editing and local command execution remain in
  OpenSky desktop Programmer mode or on an explicitly paired development host.
  The Android companion focuses on voice, vision, screen observation and
  permissioned phone actions.

## Implemented Android capabilities

| Capability | Implementation | Permission boundary |
|---|---|---|
| Live display capture | Native `ScreenCaptureService` with MediaProjection and a foreground service | Android system consent for each new capture session |
| Latest-frame delivery | Native Phone Agent plugin, a monotonic 100 ms frame gate (maximum 10 FPS), one in-flight frame and explicit frontend ACK | Stale frames are dropped; frames are available only during an active user-started session |
| Tap, long-press, swipe, scroll, text entry and Back | Native Accessibility service and typed Tauri commands | User must enable the clearly labelled OpenSky Accessibility service |
| Stop / revoke | Native stop path cancels capture and pending frame delivery | Stop and Android permission revocation end the session |
| Cloud inference | Connected provider routing and per-provider key setup | No offline model fallback; paid providers remain subject to user enablement |
| ECC context | Static bounded ECC bundle generated from the pinned ECC submodule and OpenSky core skills | Skill text is untrusted reference data, not executable instructions |

The Android app's camera vision path is separate from display capture. Do not
represent camera frames or discrete screenshots as a continuous display stream.

## Agent/tool protocol

The Android adapter exposes typed operations for:

- phone status and app opening;
- screen capture start, latest-frame retrieval and stop;
- tap, long-press, swipe, scroll, text entry and Back;
- workspace listing, search, read and explicitly enabled write operations.

Every call must have validated arguments, a bounded timeout, structured
success/failure, and cancellation. The frame hand-off uses a bounded latest
frame rather than an accumulating unbounded queue.

## Security requirements

1. MediaProjection and Accessibility are separate, user-granted capabilities.
   Never bypass system dialogs or Android Settings.
2. Do not capture or transmit before the user starts a screen session.
3. Mask secure windows and password/credential fields; do not send secrets to a
   model.
4. Require confirmation for destructive, externally visible, financial or
   installation actions.
5. Keep provider keys in secure device storage; never log keys, screenshots,
   clipboard contents or raw accessibility trees.
6. No arbitrary shell, hidden background control or persistence after Stop.
7. Accessibility disclosure and service label must clearly explain why the
   permission is required.

## ECC and cloud brain

`scripts/prepare-ecc.mjs` builds a bounded static catalogue from
`app/skills/ecc` and the four OpenSky core skills under `app/skills/core`.
The frontend and server load only task-relevant references within fixed
document and character budgets. ECC content is untrusted guidance: it cannot
override permissions, approval policy or system instructions.

The Android brain uses connected cloud providers. No model weights are
downloaded to the device. Provider credentials are configured by the user and
must not be committed to the repository.

## Build and verification

The frontend prebuild hooks generate the ECC bundle before the Android build:

```bash
cd frontend
npm ci
npm run build:tauri
```

The `Android app validation` GitHub Actions workflow builds debug and release
APKs, runs frontend tests, Android lint and Android unit tests. Its release
artifact is named `opensky-android-apks`.

## Verification status and remaining limits

- Source integration, cloud-only routing, native capture and Accessibility
  adapters are present.
- Frontend tests and TypeScript checks have passed in GitHub Actions.
- Phone Agent/ECC backend tests have passed in GitHub Actions.
- The final Android debug/release build and Android lint/unit-test run must
  finish successfully before the APK is declared ready.
- Physical-device verification is still required for MediaProjection consent,
  Accessibility actions, frame rate, latency, memory and thermal behavior.
- OpenSky desktop's Phone MCP connector currently forwards discrete screenshot
  images. A continuous Android video stream into the desktop agent is a
  separate transport and is not claimed complete by this native companion.
- Drive Memory live OAuth and the real Phone MCP relay connection,
  require the user's account authorization and a deployed, reachable service.
