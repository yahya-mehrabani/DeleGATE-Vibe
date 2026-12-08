# ADR-0002: Modular monolith with process-shaped runtime/isolation interfaces

**Status:** proposed · **Date:** 2026-12-08

## Context
Phase 1 presented monolith (Option 1) vs control-plane + per-worker runners (Option 2). No evidence
yet justifies distribution.

## Decision
Build Option 1, but define supervisor and isolation contracts as process-shaped operations
(spawn/argv/env/cwd; profile/verify/canary) so Option 2 is a deployment change, not a contract change.

## Consequences
Simplest auditable core now; small refactor cost later bounded by the contract boundary.
