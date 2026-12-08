# Phase 8 — Release Readiness Assessment

**Date:** 2026-12-08 (re-assessed after Phases 4–7) · **Assessed state:** task branch
`vibe/delegate-foundation-81a544` (commit + push explicitly authorized by the owner).

## Gate summary

| Gate | Status | Basis |
|---|---|---|
| Functional acceptance | **CONDITIONAL** | Phases 3–7 implemented and tested (53 pytest tests, incl. 6 live-agent integration tests): execution baseline, diagnostics, delegation MVP (DAG/selection/policy/approval), benchmark harness, onboarding. No user-facing CLI yet; heterogeneous real-agent E2E needs a second installed agent |
| Security / isolation | **CONDITIONAL** | Fail-closed namespace envelope with per-instance canaries (net deny/allow, tmpfs privacy, env stripping); network egress only via ADR-0004 policy + canary; `/tmp`-state ephemerality hazard closed fail-closed. Filesystem confinement outside the worktree remains a documented partial boundary (T2 residual) |
| Reliability / recovery | **CONDITIONAL** | Timeout/cancel/reap/crash/orphan semantics tested; adjudication truthful (exit code + self-report never sufficient). Orchestrator-level restart recovery not implemented |
| Performance / resource bounds | **NOT ASSESSED** | Bounded buffers/caps implemented; no capacity measurements at scale |
| Supply chain / licensing | **PASS (trivially)** | Zero runtime dependencies (stdlib only); pytest as dev dependency; Apache-2.0; no copied code; OpenCode used as an external CLI, not a dependency |
| Data lifecycle / privacy | **CONDITIONAL** | Redaction boundary + secret-free fingerprints tested; retention/purge policy not implemented (Q-3 open) |
| Packaging / install / upgrade / rollback | **FAIL** | No packaging; scripts are repo-relative; no clean-environment install validation |
| Observability / operator docs | **CONDITIONAL** | Audit log + correlation IDs + phase reports + diagnostics JSON; runbooks incomplete |
| Usability / first-run | **FAIL** | No user-facing CLI (Python API + two scripts only) |

## Overall status: **READY WITH EXPLICIT LIMITATIONS** (for the tested configuration only)

- The supported configuration — Linux (Debian 13, kernel 6.18, non-root, user
  namespaces), Python 3.12, namespace isolation, deterministic mock worker, and OpenCode
  v2.4.6 (no-auth free models, cost 0 observed) as a live worker under the net-allow
  profile — has passing acceptance tests across Phases 3–7.
- **NOT READY** for: multi-agent cross-family comparison/review (needs ≥1 more agent
  CLI + owner answers Q-2/Q-4), production operation (no packaging/CLI/retention), and
  any platform other than the tested Linux configuration.
- No known failing test: all 53 tests pass; limitations above are scope gaps, not
  defects.

## Supported-configuration matrix (honest)

| Configuration | Status | Evidence |
|---|---|---|
| Linux + mock worker + namespace isolation (net-deny) | **Tested** | 43 mock-path tests |
| Linux + OpenCode v2.4.6 + namespace isolation (net-allow, ADR-0004) | **Tested** | 6 live integration tests; 6 diagnostic probes; 4/4 benchmark trials |
| Same host, Docker/container isolation | **Unsupported here** (daemon unavailable; backend fails closed) | test_isolation |
| WSL2, macOS, Windows | **Unverified** (never tested) | — |
| Claude Code / Codex CLI / Antigravity CLI / Copilot CLI as workers | **Unverified** (documentary research only; not installed) | Track A synthesis |
| Herdr as runtime supervisor | **Not integrated** (candidate documented in Track B) | Track B synthesis |
| Model-based selector | **Deferred with reason** (no benefit demonstrable; would be default-off) | phase-6 report |

## Quick start (tested)

```bash
python3 -m pip install pytest                 # dev dependency only
python3 -m pytest tests/ -q                   # 53 tests; live-agent tests skip if opencode absent
python3 scripts/run_diagnostics.py opencode   # bounded live diagnostics in verified isolation
python3 scripts/run_benchmark_opencode.py     # mini-benchmark (2 tasks x 2 trials, n=2 honest)
```

Persistent state must live outside `/tmp` (enforced fail-closed); override the test
persistent root with `DELEGATE_PERSIST_ROOT`.

## Minimum external actions to close the remaining gaps

1. Owner ratification of charter/decision-register/ADRs (B-3; ADR-0004 is PROPOSED).
2. Install ≥1 further agent CLI + answer Q-2 (auth/ToS) and Q-4 (budget) → unblocks
   heterogeneous E2E, cross-family adversarial review, and meaningful benchmarks.
3. Packaging + user-facing CLI + retention policy (next phase of work; no external
   blocker).
4. Docker-capable host or bubblewrap for a second isolation backend.

## Known defects / limitations

- `unshare --mount-proc` unsupported in the outer container (omitted; documented in
  ADR-0003 scope).
- Filesystem write confinement beyond the worktree is partial in the namespace profile;
  closing it requires the container backend or a pivot_root design.
- net-allow profile egress scope is host-wide (no per-domain filtering) — recorded
  residual risk in ADR-0004.
- Orchestrator restart recovery, retention/purge, packaging, and a user-facing CLI are
  unimplemented (scope, not defects).
- OpenCode observed model identity is not present in its v2.4.6 event envelope → always
  recorded Unknown (never guessed).

## Evidence

- Tests: `python3 -m pytest tests/ -q` → **53 passed** (2026-12-08; includes 6
  real-agent tests and 2 fail-closed regression tests added this session).
- Diagnostics: `docs/implementation/phase-4-opencode-diagnostics.json`.
- Benchmark: `docs/evaluation/opencode-mini-benchmark.json`.
- Phase reports: `docs/implementation/phase-3..7-*.md`; ADRs: `docs/architecture/decisions/`;
  contracts: `docs/contracts/contracts-v1.md`; research: `docs/research/phase-1/synthesis/`.
