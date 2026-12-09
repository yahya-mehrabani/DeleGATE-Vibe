# Phase 3 — Execution Baseline Report

**Date:** 2026-12-08 · **Scope:** minimal secure execution foundation per master roadmap; ADR-0001/0002/0003; contracts C-002..C-005 v1.

## Implemented (Python 3.12, stdlib-only runtime deps; pytest for tests)

| Module | Responsibility | Key guarantees |
|---|---|---|
| `delegate/events.py` | C-002 types: `SpawnRequest`, normalized events, `Outcome` (7 terminal states), `adjudicate()` | exit code/self-report never adjudicate; `unknown` first-class; parse errors never abort streams |
| `delegate/policy.py` | Deterministic policy service (C-003) | deny codes: isolation-unverified, stale security evidence, invalid deadline, budget exceeded, no fingerprint, network-unpermitted; decisions digested + append-only |
| `delegate/isolation.py` | Envelope (C-005, ADR-0003) | `namespace` backend: user+mount+pid+ipc+**net** namespaces via unshare, private tmpfs, envelope-owned env allowlist (credential-shaped vars dropped); per-instance canaries (net, tmpfs privacy, env) must all pass → VERIFIED; `container` backend fails closed on this host |
| `delegate/supervisor.py` | Runtime supervisor | argv-only spawn, bounded line/ring buffers + capped redacted raw capture, deadline/cancel with SIGTERM→SIGKILL on the process group, reaping, reconciliation via `adjudicate()` |
| `delegate/workspace.py` | Provisioner (C-004) | per-attempt worktree + branch + artifact dir; idempotent release; refuses to release paths outside its root |
| `delegate/fingerprint.py` | Config fingerprints | canonical sha256 over 15 declared fields; deterministic; rejects secret-shaped keys/values; unknown fields ignored |
| `delegate/audit.py` | Redacted JSONL audit boundary | single redaction pass (default canary patterns); corrupt records quarantined |
| `delegate/mock_worker.py` | Deterministic worker | modes: success, fake_success, hang, crash, flood, leak_secret, spawn_child, garbage, traverse |
| `delegate/adapters.py` | Adapter registry + mock adapter | protocol-only knowledge; model identity extracted from events |

## Security properties demonstrated by tests

S-2 network canary (connect must fail in netns) · S-3 no spawn without VERIFIED instance (both
missing-instance and FAILED-instance paths) · S-4 timeout/cancel reap process groups; child
processes of the worker are reaped (pidns) · S-5 flood bounded, raw capture capped · S-6 synthetic
secret redacted from audit **and** raw stream capture · S-8 policy denial paths (6 reason codes) ·
S-10 fingerprint determinism + secret exclusion · T2/T7 env allowlist drops credential-shaped vars
even when explicitly passed · T3 forged success (`fake_success`: exit 0 + "done" claim, no
artifact) → FAILED · workspace escape-root guard · fs traverse attempt cannot touch host /tmp.

## Verification

```
python3 -m pytest tests/ -q   →  35 passed (13.4s)   [run twice: stable]
```

Test files: `tests/test_isolation.py` (5), `tests/test_policy.py` (8), `tests/test_fingerprint.py` (4),
`tests/test_workspace.py` (4), `tests/test_supervisor.py` (14) — all disposable fixtures, synthetic
secrets only, no network egress, no real agents.

## Environment notes discovered during implementation

- `unshare --mount-proc` is not permitted inside this outer container; the profile omits it
  (documented; pid namespace still active).
- Docker daemon unavailable → `container` backend returns FAILED by design (no silent fallback).

## Gate 3 assessment: **PASS (mock path) / BLOCKED (live agents)**

The safe execution path, output/event capture, timeout/cancel/reaping, workspace isolation, and
required isolation enforcement are implemented and tested with the deterministic mock worker.
Live-agent dispatch remains externally blocked (B-1: no agent CLIs on host; B-2: auth/ToS
unresolved). Per the fail-closed rule this is reported as a blocker, not simulated.
