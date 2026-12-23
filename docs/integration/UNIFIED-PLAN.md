# OpenUltron unified integration

This branch is the staging line for consolidating the existing OpenUltron work before producing a new Android APK.

## Source branches to integrate

| Pull request | Branch | Scope | Current validation caveat |
|---|---|---|---|
| #9 | `feat/audiovisual-studio-release-ci` | Studio, VidRush MCP, Drive media library, agent collaboration REST API | Latest head has no Actions runs or commit status checks; full tests and real VidRush OAuth/task round-trip remain unverified. |
| #10 | `feat/ultron-native-phone-agent` | Android MediaProjection, Accessibility, safe frame masking, native gestures, ECC integration | Latest head has no Actions runs or commit status checks; physical tablet validation remains required. |
| #11 | `feat/shared-agent-memory` | GitHub shared memory, task handoff tools, Drive/Supabase integration documentation | Latest head has no Actions runs or commit status checks; OpenUltron task smoke test and Drive-backed automatic memory persistence remain unverified. |

## Integration rules

1. Keep `main` unchanged while consolidating.
2. Rebase/merge each source against the current base and resolve overlapping files deliberately. Known overlap includes:
   - `frontend/src/lib/api.ts`
   - `frontend/src/lib/brain.ts` / `frontend/src/lib/brain.test.ts`
   - `frontend/src-tauri/src/lib.rs`
   - `src/ultron/server/ultron_brain.py`
3. Do not treat a UI control, a deployed endpoint, or an available connector as proof of a working end-to-end integration.
4. Keep secrets out of the public repository. The repository is public; shared-memory files must contain only sanitized, non-sensitive project context.
5. Keep Android MediaProjection and Accessibility permissions explicit and user-controlled. Never bypass Android consent.
6. Run backend tests, Ruff, frontend typecheck/build/tests, Android lint/unit/build and all relevant GitHub Actions after each integration stage.
7. Test real external round-trips separately: Phone capture/gesture/stop on a physical Android device; VidRush OAuth and generation; ChatGPT/Ultron task create/claim/complete/read-back; Drive list/read/archive and memory restore.
8. Build the distributable APK only from this unified branch after the integration checks pass.

## Required capabilities

- Android phone agent: live screen capture, privacy masking, tap/long-press/swipe/scroll/back/text/app launch.
- ECC runtime and agent orchestration.
- MCP discovery/invocation with explicit approval for mutating or paid tools.
- VidRush MCP and Studio.
- Shared GitHub/Supabase memory and mutual task delegation.
- Google Drive pool support, excluding the personal account `mohaosam95@gmail.com`; Drive archive/list/read is not equivalent to automatic MemoryService persistence.
- Separate Android, Windows and macOS capability adapters; report platform limitations honestly.

## Current status

Staging branch created from the current `main`. Source PRs have been inventoried and their head commits compared with `main`. No source PR has been merged yet: the branches diverge from `main`, several files overlap, and the latest heads have no CI checks. The next step is a conflict-aware integration with executable test feedback, not a blind merge.

## OpenSky Android compatibility work carried into this integration

The earlier OpenSky Android work is part of the requirements for this unified effort; it must not be treated as a new project or restarted from zero.

- Original base: independent fork/copy of the official `saadkamal/opensky` repository (MIT), with attribution and license preserved.
- Target device: Samsung Galaxy Tab T505, Android 12. Deliver a working Android APK first; USB-portable operation is a later milestone.
- Existing OpenSky baseline recorded in the earlier work: AI chat, voice input/output, encrypted provider key handling, project file tools, Phone-MCP controls, and four ECC skills.
- Planned Android live-screen path: native frame subscription/capture, transport frames to the agent, screen understanding, lifecycle-safe stop/release, and latency/reconnect tests. The app should provide one coherent OpenSky experience with Phone-MCP controls and live screen, not duplicate disconnected activities.
- Android permissions remain explicit: MediaProjection consent, Accessibility/Shizuku where required, clear session stop controls, and no permission bypass.
- Earlier documentation references: `docs/OPENSKY_LIVE_STREAM.md` and `docs/ANDROID_LIVE_STREAM.md` in the OpenSky work.
- Preserve the maintainer's stated priority through 2026-12-31: focus on bugs, stability and tests; avoid large new features unless needed for compatibility.

### How this relates to OpenUltron

OpenSky and OpenUltron are distinct codebases and must not be represented as already merged at repository level. For this integration, carry forward and reconcile the OpenSky Android compatibility requirements with OpenUltron's native Android Phone Agent work in PR #10. Reuse compatible implementations only after inspecting their source, licenses, package/application IDs, manifests, permissions, build systems and tests. Avoid duplicating Android capture/accessibility services. The target outcome is a single coherent Android agent experience and a verified APK, while preserving the independent OpenSky fork's provenance and license.

No OpenSky source code has been imported or merged into this staging branch by this documentation update; this section records the recovered scope and integration requirement only.
