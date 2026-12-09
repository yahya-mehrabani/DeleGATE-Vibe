# Phase 4 — Diagnostics, capability profiles, and evidence registry

- Date: 2026-12-08
- Scope: operational capability discovery for one real agent (OpenCode v2.4.6) plus the
  mock adapter; no task-quality rankings (Phase 6).
- Status: **CONDITIONAL PASS** — engine, registry, and profiles implemented and exercised
  against a real agent; only one agent family is probed; other agents remain `Unknown`.

## What was built

- `delegate/diagnostics.py`
  - `EvidenceRecord` (fingerprint, dimension, level, scope, procedure, result, timestamp,
    environment, limitations) and `EvidenceRegistry` — append-only JSONL; superseded
    records keep provenance; `latest()` and `security_evidence_fresh()` implement
    freshness-aware lookup keyed by configuration fingerprint.
  - `DiagnosticEngine` probes, each bounded (per-probe deadline) and executed inside a
    verified isolation instance: `binary`, `headless_echo`, `structured_output`,
    `session_resume`, `model_identity`, `permission_edit_behavior`.
  - `CapabilityProfile` keyed by `canonical_fingerprint` (secret-free by construction;
    forbidden key/value parts raise).
- `scripts/run_diagnostics.py` — operator entry point; writes a JSON report.
- Raw evidence for this run: `docs/implementation/phase-4-opencode-diagnostics.json`.

## Live results — OpenCode v2.4.6 (Observed, 2026-12-08)

Fingerprint: `cfg-178deaa2d3c90998587d64d0` (fields in the JSON report; includes
isolation policy `net-allow;tmpfs-private`, `auth_method_class: none`).

| Dimension | Result |
|---|---|
| `operational.binary` | present; `opencode v2.4.6` |
| `operational.headless_echo` | exit 0; 1 text event; terminal outcome `unknown` (no validation bound — correct: no artifact to check) |
| `operational.structured_output` | `--format json` JSONL; event types `status`, `text`; 0 parse errors; not truncated |
| `operational.session_resume` | session created AND resumed (codeword recalled across two independently verified isolation instances) |
| `operational.model_identity` | observed model id absent from the v2.4.6 event envelope → recorded **Unknown**, not guessed |
| `operational.permission_edit_behavior` | headless run performed the requested file edit; exit code matched the artifact check (`exit_code_honest: true`) on this single trial |

All probes ran inside canary-verified `net-allow` namespace envelopes (ADR-0004).

## ADR-0003 amendment (Verified in this environment)

The namespace profile overmounts `/tmp` with a private tmpfs. Any worker-visible
persistent state addressed by absolute path (session stores, XDG data dirs) MUST live
outside `/tmp`. OpenCode's session DB written to a `/tmp`-under `XDG_DATA_HOME` was
silently ephemeral across namespace instances — observed as a failed session-resume probe.
Fix: envelopes whose `state_dir` is under `/tmp` now FAIL verification (fail-closed);
test fixtures provision state under a persistent root (`DELEGATE_PERSIST_ROOT`, default
`~/.cache/delegate-test`).

## Evidence discipline

- Levels used: `Observed` (all probes above), `Declared` (adapter capability
  declarations), `Unknown` (observed model identity, unprobed dimensions, agents not
  installed). Nothing was upgraded from a smoke test to a quality claim.
- Freshness: `security_evidence_fresh()` gates unattended dispatch (used by the Phase 5
  orchestrator and Phase 6 harness); stale/missing security evidence blocks dispatch with
  `E_STALE_SECURITY_EVIDENCE` (tested).
- Invalidation: fingerprints include agent version, model, invocation mode, permission
  policy, isolation backend/policy, runtime, OS/kernel, extensions, auth class; any
  relevant change produces a different fingerprint and the old evidence no longer
  satisfies fresh-security checks for the new fingerprint.

## `not tested` vs `unsupported` vs `failed` vs `expired`

- Not tested → dimension absent from the registry for the fingerprint (returns
  `Unknown`/not-fresh).
- Unsupported → probe refuses with a precise reason (e.g. container backend on this host:
  FAILED with "backend 'container' unavailable").
- Failed → probe ran and recorded a failing result (e.g. `exit_code_honest: false`).
- Expired → record exists but older than the freshness window; dispatch refused.

## Operator interface

```
python3 scripts/run_diagnostics.py opencode [state_dir]
```

Prints and saves the JSON report; every probe is bounded, cancellable (supervisor
deadline/cancel), audited, and reproducible from the recorded procedure strings.

## Gate 4 assessment

- Fingerprint determinism, invalidation, expiry, unknown-vs-unsupported, synthetic
  canaries, malformed output, no-secret-leakage: **tested** (pytest suite; 53 tests).
- Real-agent diagnostics executed end-to-end in verified isolation: **done for opencode**.
- Remaining for full pass: probe additional agent families when installed and
  policy/ToS-permitted (claude/codex/agy/copilot — not installed; see assumptions B-1).

## Execution boundary and security posture (v1.1, 2026-12-08)

Diagnostics is a separate execution path from orchestrator dispatch. Explicitly:

1. Probes may execute a **real agent** (OpenCode) through `WorkerSupervisor`.
2. Probes do **not** pass through the orchestrator's `PolicyService`: no dispatch
   budget, no evidence-gated authorization, no C-003 guarantees apply here.
3. Probes use the **network-allow** profile: egress is **host-wide**, not
   destination-scoped.
4. The filesystem outside the private `/tmp` mount is **not confined**.
5. OpenCode tool/MCP/plugin permission enforcement is **not** provided by DeleGATE;
   CLI defaults are permissive and unmodified.
6. Diagnostics must remain an explicit, operator-initiated operation in a disposable
   or otherwise approved environment; `scripts/run_diagnostics.py` prints a warning
   to stderr to that effect.
7. Evidence records produced here describe the tested configuration only. They are
   not a general security certification, and they must not be attributed the
   orchestrator's dispatch guarantees.
