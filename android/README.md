# Open Ultron for Android

The Ultron HUD on your phone. OpenUltron is the only Android app; phone-control capabilities are native services registered by its own Tauri shell. The Phone MCP application is not embedded, launched, or required.

## AI and connectivity
- Ultron uses cloud inference through the configured AI provider or the linked PC.
- There is no on-device Gemma model, model download, or offline LLM fallback.
- Without a configured cloud provider or reachable linked PC, Ultron explains that it needs a cloud brain instead of silently switching to a local model.
- Provider and PC-pairing keys are encrypted with an AES-GCM key held by Android Keystore. Provider keys are sent only to their configured HTTPS provider; the native bridge uses a strict host allowlist and disables redirects when sending a key.

## Live Android screen sharing
1. Open Ultron and tap the screen-share icon in the message dock.
2. Android displays its own screen-capture consent dialog. Choose to share.
3. Android shows an ongoing foreground notification while capture is active.
4. Ultron receives bounded JPEG frames (latest frame only; older frames are dropped).
5. When you ask a question, Ultron sends the latest frame to the selected cloud model.
6. Tap the icon again to stop. Leaving the app also stops the capture session.

Screen capture is not started silently or in the background. Android secure windows may be blanked by the OS. Passwords and protected content must not be expected to appear in frames.

## Phone actions
Ultron can use these native actions only after you explicitly enable **Ultron phone control** in Android Accessibility settings:
- Tap and long-press (normalized screen coordinates)
- Swipe, scroll, enter text in the focused field, and press Back
- Open an installed app by package name
- Open an HTTP(S) URL

Accessibility and screen sharing are separate permissions. Enabling Accessibility does not start screen capture. Disabling the service immediately removes action capabilities. Actions are bounded and typed; arbitrary shell commands are not exposed.

## Live screen and phone control

- Enable **Ultron phone control** in Android Accessibility settings using the HUD button. This is a visible, user-granted permission for taps, gestures, text entry, scrolling and Back.
- Screen sharing also requires that permission so password fields can be blacked out. Android then shows its own MediaProjection consent dialog for each sharing session.
- If Accessibility is disabled during sharing, Ultron fails closed: the stream is blacked out and the session stops.

## Android workspace access

- Tap the folder control in the HUD and choose a folder using Android's system document picker.
- Ultron can list folders, search supported text/code files, and read files inside that grant.
- Writes are disabled by default. Tap the write control and confirm to enable them for the current app session; they reset to disabled when the app is restarted.
- The workspace adapter does not expose shell commands or file deletion. Reads are limited to supported text/code formats and 1 MB per file.

## Link your PC (optional)
1. Install Tailscale on the PC and the phone, and sign in to the same account.
2. On the PC, expose the Ultron API on your private tailnet.
3. In the Ultron HUD on the PC, open Settings > Phone > Pair my phone.
4. On the phone, scan the QR code and approve linking.

When linked, Ultron can use the PC's configured brain and shared history. Phone capture and accessibility actions remain local to the Android device.

## Build
Needs JDK 17, Android SDK Platform 37, Android NDK 27, and Rust's Android target.

```sh
cd frontend && npm ci && npm run build:tauri
cd ../android && ../frontend/node_modules/.bin/tauri android build --apk --debug --target aarch64
```

The APK lands in src-tauri/gen/android/app/build/outputs/apk/.