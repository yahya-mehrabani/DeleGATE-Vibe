# ADR-0003: Isolation profiles, verification, and fail-closed dispatch

**Status:** proposed · **Date:** 2026-12-08

## Context
Charter §4.1–4.2: unattended execution requires enforced, verified boundaries; silent fallback is
prohibited. Host has working user namespaces, no Docker daemon, no bwrap/gVisor.

## Decision
Two profiles: `namespace` (implemented: unprivileged `unshare` with mount/IPC namespaces, isolated
tmpfs, env allowlist, no shared network namespace) and `container` (declared; returns FAILED while
the daemon is unavailable). An isolation instance is usable only in state VERIFIED after its
activation check and canaries (network egress attempt fails; writes outside worktree fail; env
canary absent). The supervisor refuses to spawn workers without a VERIFIED instance. No degraded
mode exists.

## Alternatives
Agent-provided sandboxes only — rejected: externally unverifiable (Track A §4); best-effort
monitoring-only — violates charter.

## Consequences
On hosts without userns or container runtimes, unattended dispatch is impossible and is refused —
that is the intended behavior. Live-agent diagnostics remain blocked until B-1/B-2 close.
