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
