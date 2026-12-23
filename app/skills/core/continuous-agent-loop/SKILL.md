---
name: continuous-agent-loop
description: Patterns for continuous autonomous agent loops with quality gates, evals, and recovery controls.
metadata:
  origin: ECC
---

# Continuous Agent Loop

This is the canonical ECC continuous loop skill. It supersedes the older autonomous-loops alias.

## Loop Selection

- Use a sequential loop for ordinary implementation work.
- Use strict CI/PR control when changes must pass repository gates.
- Use RFC/DAG decomposition for large tasks with independent workstreams.
- Use exploratory parallel generation only when independent alternatives can be evaluated safely.

## Production Quality Cycle

1. Decompose the goal into verifiable work items.
2. Define acceptance criteria and deterministic checks before implementation.
3. Implement a bounded work item.
4. Run its focused tests and relevant project checks.
5. Review the diff and security boundaries.
6. Record evidence and update the remaining plan.

## Failure Modes

- Repeating retries without a changed hypothesis.
- Continuing after the same root cause recurs.
- Reporting completion without a passing artifact check.
- Unbounded model escalation, tool calls, cost, or elapsed work.

## Recovery

- Stop the current loop when progress stalls.
- Preserve the failing evidence.
- Reduce scope to the smallest failing unit.
- Change the hypothesis before retrying.
- Resume only with explicit acceptance criteria and a bounded next step.

## Open-sky Adaptation

Every task must have a completion check. A loop may continue autonomously while its granted capabilities remain valid, but Stop, revoked permissions, ambiguous targets, or required user approval halt the relevant action. A model-generated status of "done" is never proof of completion.
