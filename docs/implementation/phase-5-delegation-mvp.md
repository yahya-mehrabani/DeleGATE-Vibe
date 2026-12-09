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
- `DelegationOrchestrator.run_stage()` — one trust chain per dispatch, in order: canonical
  configuration fingerprint, per-attempt worktree provisioned through the C-004
  `WorkspaceProvisioner` (no plain-directory fallback; no repo configured → `blocked`),
  verification of a fresh isolation instance, registration of instance-bound security
  evidence (registry write failure → fail-closed `blocked`), then policy authorization
  (`PolicyService.evaluate_dispatch` consumes the actual `Verification` and the registered
  `EvidenceRecord`; no caller-supplied `VERIFIED` constant exists), supervised run, and a
  finally-guarded exactly-once policy slot release on every exit path. Pre-authorization
  failures release the partially provisioned worktree through the provisioner's safe API
  and never consume a slot; a worktree that backed a run is retained for human review.
- `DelegationOrchestrator.run_plan()` — DAG execution; independent stages run concurrently
  (bounded `max_parallel`, thread pool; each stage gets its own workspace, home, and
  isolation instance — no shared mutable state); a stage whose dependencies did not
  succeed is `blocked` with the precise reason. An ordinary exception from one stage
  becomes a truthful terminal `failed` result (redacted `stage_failed` audit event); it
  never aborts independent stages, and dependents of the failed stage are `blocked`.
  `KeyboardInterrupt`/`SystemExit` are not converted into stage results.
- `DelegationOrchestrator.decide()` — explicit human acceptance/rejection with recorded
  reason, bound to the exact recorded attempt id (mismatched attempt or workspace
  raises without mutating anything or writing an audit event); only `succeeded` and
  `partial` stages are decidable; `accepted`/`rejected` are terminal and immutable;
  every valid decision is audit-logged as `human_decision` with the workspace identity.

Terminal states map from the C-002 outcomes: `succeeded`, `failed`, `blocked`, `partial`,
`cancelled`, `timed_out`, `unknown` — plus the human-decided `accepted` / `rejected`.
Exit codes and worker self-reports are never verdicts; adjudication requires validation
and/or artifact evidence.

## Tests (`tests/test_orchestrator.py`, 8 tests)

- topological ordering, cycle rejection, unknown-dependency rejection.
- pin precedence and transparent rule fallback (including "no registered adapter").
- single-worker end-to-end: worktree provisioning → verification → instance-bound evidence
  registration → policy gate → dispatch → artifact check → `succeeded` → human `accepted`
  with reason.
- upstream failure (validation fails) blocks the downstream stage with reason.
- unverifiable isolation (FAILED instance) blocks dispatch before policy, with no slot
  consumed; a missing repo root blocks instead of creating a plain directory.
- two same-agent workers in parallel: distinct attempts, distinct worktrees/branches, AND
  distinct isolation instances.
- human rejection recorded in the audit log; decisions on unknown stages rejected.
- policy denial raises `PolicyDenied` (exception-backed gate).

Trust-chain, slot-lifecycle, and workspace-provisioning regressions live in
`tests/test_trust_chain.py`, `tests/test_orchestration_lifecycle.py`, and
`tests/test_workspace_integration.py`.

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
