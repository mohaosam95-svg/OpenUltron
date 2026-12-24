---
name: android-clean-architecture
description: Clean Architecture patterns for Android and Kotlin projects, including domain, data, presentation, repositories and use cases.
metadata:
  origin: ECC
---

# Android Clean Architecture

Keep Android application layers separated and dependency direction explicit.

## Suggested Modules

- app: Android entry point, dependency injection and navigation
- core: shared primitives and error types
- domain: pure Kotlin models, use cases and repository interfaces
- data: repository implementations, local and remote data sources
- presentation: Compose screens, ViewModels and UI state
- design-system: shared visual components

## Dependency Rules

- app may compose presentation, domain, data and core.
- presentation depends on domain and design-system.
- data depends on domain and core.
- domain depends only on core or has no framework dependencies.
- core depends on nothing.

The domain layer must not import Android framework, database entities, network DTOs or presentation classes.

## Use Cases and Repositories

Represent each business operation as a focused use case. Keep repository interfaces in domain and implementations in data. Map persistence and network models into domain models at the data boundary.

Use structured coroutines and lifecycle-aware scopes. Avoid GlobalScope and business logic in ViewModels.

## Error Handling

Use typed success/failure results. Map internal errors to safe user-facing UI states without leaking credentials, stack traces or private data.

## Open-sky Android Adaptation

The Android app must own the agent session lifecycle, permission prompts, Stop control and visible activity indicator. Phone MCP remains a separately permissioned device-control adapter; it does not silently grant the agent screen access.
