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

## Existing OpenSky / ULTRON PRO MAX project — primary workstream

The primary existing project is the user's fork `mohaosam95-svg/Open-sky`, not a new repository or a new Android implementation. Continue from its existing branch `feat/opensky-full-platform`.

Verified GitHub state at the time of this update:
- `feat/opensky-full-platform` is 139 commits ahead of `main` and 0 behind; it contains 43 changed files relative to `main`.
- The branch includes the pinned ECC submodule at `app/skills/ecc` (upstream `affaan-m/ECC`, revision `58749dcbb288910eafe63fe521fe4180beb05596`; catalog recorded as 329 skills, 99 commands, 72 agents).
- It includes the pinned OpenUltron submodule at `integrations/openultron` (upstream `codeWithNitish01/OpenUltron`, revision `655b514d8ec42af41abf13d066d8156e2bfff2e7`, Apache-2.0).
- It includes the programmer-agent implementation, Git/workspace/tool modules, four project-specific core skills, ECC catalog integration, and cross-platform programmer-mode documentation.
- Existing Android live-stream engineering log is `docs/ANDROID_LIVE_STREAM.md`; it explicitly records that Android continuous streaming is still in progress and requires physical-device validation.
- `docs/OPENULTRON_INTEGRATION.md` defines OpenUltron as the connected cloud inference/agent gateway and Phone MCP as the Android control bridge. Do not configure Gemma/Ollama/offline models as substitutes.

The intended product is **ULTRON PRO MAX**: continue the existing Open-sky work and its ECC/OpenUltron/Phone-MCP integrations as the primary source of truth. OpenSky and OpenUltron remain distinct upstream codebases/submodules; do not flatten, duplicate, or pretend they are already one repository.

### Android and OpenUltron repository relationship

The separate fork `mohaosam95-svg/OpenUltron` and its PRs #9, #10 and #11 are secondary sources to inspect for reusable work only. In particular, PR #10's native Android Phone Agent may contain components relevant to the existing Phone-MCP Android path. Compare it against the implementation already in `mohaosam95-svg/Open-sky` before reusing anything; avoid duplicate MediaProjection, Accessibility, agent, or streaming services. Do not switch the primary workstream to the OpenUltron repository or rebuild the product from that codebase alone.

### Preservation and next steps

1. Preserve all existing commits and branches in `mohaosam95-svg/Open-sky`; do not reset or replace `feat/opensky-full-platform`.
2. Continue from `feat/opensky-full-platform`, inspect its Android implementation and the Phone-MCP repository/bridge, then implement the missing end-to-end live stream and device control integration.
3. Validate ECC submodule initialization, catalog loading and programmer-agent tests.
4. Validate connected OpenUltron API routing and Phone MCP permissions/session lifecycle.
5. Build and test the Android APK on the Samsung Galaxy Tab T505 (Android 12); do not claim compatibility from compilation alone.
6. Only after the existing OpenSky work is verified should reusable changes from the separate OpenUltron PRs be selectively incorporated.

This document update records the recovered project direction. It does not claim that the APK, Android streaming, or full ULTRON PRO MAX integration is complete.
