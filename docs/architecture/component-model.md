# Component Model

**Status:** proposed · Each component: responsibility, public contract, dependency direction, prohibited knowledge.

| Component | Responsibility | Public contract (see `docs/contracts/`) | May depend on | Must NOT know |
|---|---|---|---|---|
| **Orchestrator** | Task intake, stage DAG, attempt lifecycle, dispatch decisions, final states | C-001 Task/Stage/Attempt | policy, selector, registry, validator, supervisor facade | any agent CLI flag names |
| **Policy service** | Deterministic authorization: dispatch preconditions, isolation requirements, evidence freshness, budget, scope | C-003 PolicyRequest/Decision | registry (read), config | any worker; any LLM output |
| **Agent adapters** | Build argv for one CLI; parse its stdout/stderr/JSONL into normalized events; map its permission semantics; report requested vs observed model | C-002 WorkerEvent; adapter registry interface | nothing above supervisor | policy decisions; other adapters |
| **Runtime supervisor** | Process creation (argv, cwd, env allowlist), stream capture with bounded buffers, timeout, cancellation, process-group termination, orphan reaping, exit/event reconciliation | C-002 (spawn/run/watch) | isolation (verify before launch) | agent protocols (delegates to adapters) |
| **Workspace provisioner** | Create per-worker worktree + branch + artifact dir; idempotent cleanup; patch export | C-004 Workspace | git; filesystem | agents, policy |
| **Isolation envelope** | Construct, **activate, and verify** an isolation profile (namespace/tmpfs today; container profile declared-unverified); run canaries; refuse on failure | C-005 Isolation | OS primitives (unshare), config | agents, orchestrator |
| **Capability registry** | Store capability profiles + evidence records keyed by configuration fingerprint; freshness/invalidation | C-006 Evidence | storage | policy internals |
| **Selector** | Manual pin first; deterministic rules second; optional model selector (default off) over eligible candidates only | C-007 SelectionRequest/Result | registry (read-only) | permission/isolation mutation |
| **Validator** | Objective checks: diff presence/scope, build/test/lint commands, artifact integrity | C-008 ValidationReport | workspaces | agent self-reports (ignored as proof) |
| **Audit/event log** | Append-only, redacted, correlation-ID'd JSONL | C-002 envelope | nothing | — |

Dependency direction is strictly downward in the list above; the policy service is the only
component that may veto, and the isolation envelope is the only component that may assert
"isolation verified". The mock worker implements the same C-002 event surface so every downstream
component is testable without real agents.

## Concurrency model

- One orchestrator loop; worker supervision is thread-per-worker in Phase 3 (bounded by config);
  no shared mutable worker state; each worker owns its worktree exclusively.
- Output parsing is incremental (line-buffered, bounded ring buffers); raw bytes retained on disk
  with redaction at the audit boundary, never in memory unbounded.
