---
name: agent-security-hardening
description: Security hardening for agent runtimes that process untrusted content, invoke tools, write files, manage credentials and autonomous workers.
metadata:
  origin: ECC
---

# Agent Security Hardening

Treat model output, retrieved content, tool output, memory and cross-agent messages as untrusted input.

## Required Boundaries

- External integrations default to read-only.
- Grant each write capability separately.
- Validate again at the real action entry point, immediately before side effects.
- Fail closed if identity, target, ownership or containment cannot be proven.
- Irreversible actions require authorization for the exact operation and resource plus explicit confirmation or a valid scoped pre-approval.
- Bound inputs, outputs, retries, tool time and persistent state.

## Filesystem

- Reject absolute user paths and traversal components.
- Resolve candidate paths and prove component-aware workspace containment.
- Reject symlink escapes and Windows-unsafe path components.
- Create sensitive files with restrictive permissions.
- Clean temporary data in finally paths.
- Never put credentials in model context, command arguments, logs or errors.

## Network

- Allow only required URL schemes and destinations.
- Reject embedded URL credentials.
- Revalidate every redirect and connected peer for attacker-controlled destinations.
- Never forward credentials across origins without fresh authorization.

## Tool Output

- Read with byte limits.
- Preserve structured fields and sanitize control characters.
- Mark truncation explicitly.
- Malformed output is a typed failure, not an empty success.

## Verification Gate

Test the real tool entry point and prove:

1. Untrusted instructions cannot trigger writes.
2. Irreversible actions without authorization leave no side effect.
3. Cross-workspace identifiers are rejected.
4. Traversal and symlink escapes leave the filesystem unchanged.
5. Failed operations leave no credential-bearing temporary files or logs.
6. Oversized or malformed tool output is rejected deterministically.

Mock-only tests do not prove OS permissions, symlink handling, subprocess isolation or network egress controls.
