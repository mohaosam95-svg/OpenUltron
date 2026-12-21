# Ultron native phone agent integration

This document is the implementation contract for the Android-native agent. It deliberately does not embed, launch, or depend on the Phone MCP application.

## Product boundary
- OpenUltron remains the only Android application and owns its HUD, conversation, model routing, permissions, and user-visible controls.
- Reuse the capabilities and protocol ideas from the Phone MCP work, not its app, Activity, package, or UI.
- Cloud inference is the required default. Do not select, download, warm, or silently fall back to Gemma/Ollama/local LLMs for this integration.
- Desktop control remains a separate platform adapter. Android must never pretend that desktop UI Automation is phone control.

## Android capabilities required

| Capability | Android API / permission boundary | Acceptance test |
|---|---|---|
| Live display capture | MediaProjection consent dialog; foreground service with mediaProjection type; stop on revoke/app stop | User grants once per capture session; frames arrive continuously; revoke ends stream |
| Latest-frame stream | Single producer, bounded latest-frame buffer, JPEG quality/size cap, backpressure | Consumer never accumulates an unbounded queue; stale frames are dropped |
| Tap, long-press, swipe, scroll, text entry, Back | User-enabled AccessibilityService; explicit disclosure and enablement in Android Settings | Each action reports success/failure; coordinates are screen-relative and validated |
| Open app / URL | PackageManager + ACTION_VIEW; launch only user-requested targets | Unknown package/URL produces a safe error |
| Device state | Narrow read-only APIs; no broad shell access | Only documented fields are exposed |
| Workspace files | Storage Access Framework tree grant; read-only by default | Writes require an explicit per-session user switch and SAF grant |
| Stop / revoke | One stop path cancels capture, action execution, frame delivery and pending requests | Stop is immediate and idempotent |

## Agent/tool protocol
The Android tool adapter should expose typed tools to the Ultron orchestrator, not execute model-produced shell commands:

- phone_status
- phone_open_app, phone_open_url
- phone_snapshot, phone_stream_start, phone_stream_next, phone_stream_stop
- phone_tap, phone_long_press, phone_swipe, phone_scroll, phone_set_text, phone_back
- workspace_list, workspace_search, workspace_read, workspace_write

Every call must have a bounded timeout, validated arguments, structured result, and cancellation. The screen stream must use a latest-frame slot (not an accumulating queue), a single encoder worker, a conservative frame rate, and a hard JPEG byte limit. Frames must be released when the session stops.

## Security requirements
1. MediaProjection and Accessibility are separate, user-granted Android capabilities. Never bypass their system dialogs or settings.
2. Do not capture or transmit while the user has not started a screen-sharing session.
3. Mask secure windows and password/credential fields; do not send secrets to a model.
4. Require a confirmation for destructive, externally visible, financial, or installation actions.
5. Keep cloud keys in Android Keystore-backed storage; never log keys, screenshots, clipboard contents, or raw accessibility trees.
6. No arbitrary shell, hidden background control, persistence after user stop, or remote control without a visible active session.
7. Accessibility service must have a clear app label and disclosure explaining why it is needed.

## ECC and cloud brain
ECC content is reference material loaded by the agent runtime with bounded prompt budgets. It must not be interpreted as executable instructions or override system safety policy. The agent should select only relevant skills/rules for each task and report unavailable capabilities rather than hallucinating them.

Cloud providers use the existing OpenAI-compatible routing layer. Android native networking is only for providers that cannot be called safely from WebView due to CORS; HTTPS host allowlists must be exact and redirects disabled when an API key is attached. No provider key is committed to this repository.

## Current baseline / known gap
The current Android shell registers VoicePlugin and BrainPlugin. PhoneVision.tsx is camera vision, not display capture. The current Android README explicitly says the app cannot act on the phone and has no remote-control server. Therefore the requirements above are not yet implemented or verified by the baseline. Do not mark the feature complete until the native capture and accessibility adapters are wired into the Tauri plugin, UI controls and orchestrator, then exercised on a physical Android device.