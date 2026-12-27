---
name: agent-harness-construction
description: Design and optimize agent action spaces, typed tools, observations, recovery and context budgets.
metadata:
  origin: ECC
---

# Agent Harness Construction

Agent completion quality depends on action-space quality, observation quality, recovery quality and context-budget quality.

## Action Space

- Use stable, explicit tool names.
- Validate schemas at the action boundary.
- Return deterministic structured results.
- Prefer narrow tools over catch-all operations.
- Separate high-impact operations such as publishing, deletion, migration and permission changes.

## Observation Contract

Every tool result should expose:

- status: success, warning or error
- summary: one-line outcome
- next_actions: safe actionable follow-ups
- artifacts: paths or identifiers produced

Errors must include a root-cause hint, a safe retry condition and a stop condition. Never echo secrets.

## Context Management

- Keep invariant agent policy concise.
- Load specialist skills only when relevant.
- Refer to files rather than injecting whole repositories.
- Compact context at completed work-item boundaries.
- Preserve user intent, decisions, open risks and test evidence.

## Agent Architecture

Use a hybrid: model-driven planning for uncertain work and typed tool execution for deterministic operations. Do not let generated text become shell syntax or an unvalidated tool argument.

## Verification

Define a deterministic artifact check before work begins. Record failed and successful attempts. A manually assigned "done" status is not evidence that a validator passed.

## Metrics

Track completion rate, retries per task, pass@1/pass@3 and cost per successful task.
