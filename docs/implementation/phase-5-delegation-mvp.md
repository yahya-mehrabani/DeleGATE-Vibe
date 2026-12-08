# Phase 5 — Delegation MVP and multi-worker orchestration

- Date: 2026-12-08
- Scope: first complete delegation workflow on top of the Phase 3 execution baseline and
  Phase 4 evidence registry.
- Status: **PASS (mock path) / CONDITIONAL (real-agent path)** — full workflow tested with
  the deterministic mock worker; live-agent orchestration works through the same path
  (diagnostics + benchmark dispatches), but multi-agent heterogeneity is unproven until a
  second agent family is installed.

## What was built

`delegate/orchestrator.py`:

- `Stage` — user-authored unit of work: prompt, candidate list, optional pin, explicit
  `depends_on`, `required_artifacts`, optional deterministic `validation` callable,
  deadline. No autonomous LLM decomposition exists anywhere in the MVP.
- `order_stages()` — deterministic topological sort; rejects duplicate ids, unknown
  dependencies, and cycles.
- `DelegationOrchestrator.select_candidate()` — pin wins; otherwise first available
  candidate in the user-supplied order; every result records its selection reason.
- `DelegationOrchestrator.run_stage()` — deterministic pre-dispatch policy check
  (`PolicyService.evaluate_dispatch`; stale/missing security evidence → `blocked` with
  `policy:E_STALE_SECURITY_EVIDENCE`), verified isolation instance, per-attempt workspace
  and home under the persistent state dir, supervised run, policy slot release, audited
  terminal record.
- `DelegationOrchestrator.run_plan()` — DAG execution; independent stages run concurrently
  (bounded `max_parallel`, thread pool; each stage gets its own workspace, home, and
  isolation instance — no shared mutable state); a stage whose dependencies did not
  succeed is `blocked` with the precise reason.
- `DelegationOrchestrator.decide()` — explicit human acceptance/rejection with recorded
  reason; acceptance of a non-`succeeded`/`partial` stage raises; every decision is
  audit-logged as `human_decision`.

Terminal states map from the C-002 outcomes: `succeeded`, `failed`, `blocked`, `partial`,
`cancelled`, `timed_out`, `unknown` — plus the human-decided `accepted` / `rejected`.
Exit codes and worker self-reports are never verdicts; adjudication requires validation
and/or artifact evidence.

## Tests (`tests/test_orchestrator.py`, 8 tests)

- topological ordering, cycle rejection, unknown-dependency rejection.
- pin precedence and transparent rule fallback (including "no registered adapter").
- single-worker end-to-end: policy gate → verified isolation → dispatch → artifact check →
  `succeeded` → human `accepted` with reason.
- upstream failure (validation fails) blocks the downstream stage with reason.
- policy refusal on stale security evidence blocks dispatch (fail-closed).
- two same-agent workers in parallel: distinct attempts AND distinct isolation instances.
- human rejection recorded in the audit log; decisions on unknown stages rejected.
- policy denial raises `PolicyDenied` (exception-backed gate).

## Multi-agent behavior notes

- Same-agent N-way concurrency: verified for N=2 (isolated workspaces/homes/envelopes).
- Heterogeneous adapters: the orchestrator is adapter-agnostic (registry map); only
  `mock-agent` and `opencode` are registered today (`delegate/adapters.py`,
  `delegate/adapters_opencode.py`). Adding an agent = new adapter module + diagnostics
  run (Phase 7 workflow).
- Nested spawning: not observable/governed for headless OpenCode runs; recorded as a
  residual risk in the threat model; default remains per-process supervision with
  process-group termination.

## Gate 5 assessment

All MVP tests pass; the workflow requires no LLM selector. Human approval gates
acceptance. Remaining for full real-world pass: exercise the plan runner with two
distinct real agent families once installed (blocked on B-1/Q-2, not on DeleGATE code).
