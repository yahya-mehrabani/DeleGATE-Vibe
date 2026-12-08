# Domain Model and Lifecycle / State Machines

**Status:** proposed · Contracts referenced: C-001..C-008 in `docs/contracts/`.

## 1. Entities and invariants

| Entity | Key fields | Invariants |
|---|---|---|
| Task | id, objective, constraints, repo, deliverables, deadline, budget | immutable after creation except terminal state |
| Stage | id, task, depends_on[], template | DAG must be acyclic; stages bounded (no autonomous decomposition) |
| Attempt | id, stage, candidate config, workspace ref | one immutable ExecutionConfig per attempt; retries create new attempts (idempotent dispatch keys) |
| Worker | attempt, agent, model, effort, adapter id, session id? | process identity ≠ session identity ≠ DeleGATE identity; all three recorded separately |
| ExecutionConfig (fingerprint input) | agent version/digest, requested/resolved model, effort, invocation mode, permission policy, isolation backend+policy, runtime version, OS/kernel, loaded extensions, auth class | never contains secrets or secret derivatives |
| Workspace | worktree path, branch, artifact dir | exclusive ownership by one worker; cleanup idempotent |
| IsolationInstance | backend, profile, verification result, canary results | "verified" only if activation check + canaries passed in this instance |
| EvidenceRecord | fingerprint, dimension, level, scope, procedure, result, timestamp, environment, limitations | level ∈ {Verified, Observed, Declared, Inferred, Unknown, Contradicted}; immutable; superseded, never overwritten |
| PolicyDecision | request digest, allow/deny, reasons | append-only; denials include machine-readable reason codes |
| TerminalOutcome | one of succeeded/failed/blocked/partial/cancelled/timed_out/unknown + evidence refs | never set from exit code or self-report alone |

## 2. Worker state machine

```mermaid
stateDiagram-v2
    [*] --> PENDING
    PENDING --> PREPARING: policy ALLOW
    PENDING --> BLOCKED: policy DENY
    PREPARING --> RUNNING: isolation verified + spawned
    PREPARING --> BLOCKED: isolation/canary failure (fail closed)
    RUNNING --> RUNNING: events streamed
    RUNNING --> CANCELLED: user/policy cancel, tree reaped
    RUNNING --> TIMED_OUT: deadline, tree reaped
    RUNNING --> CRASHED: process died, outcome unresolved
    RUNNING --> EXITED: process exited
    EXITED --> SUCCEEDED: validation + evidence pass
    EXITED --> FAILED: validation fail or missing artifacts
    EXITED --> PARTIAL: some artifacts valid, task incomplete
    EXITED --> UNKNOWN: contradictory/insufficient evidence
    CRASHED --> FAILED
    CRASHED --> UNKNOWN
    SUCCEEDED --> [*]
    FAILED --> [*]
    BLOCKED --> [*]
    CANCELLED --> [*]
    TIMED_OUT --> [*]
    PARTIAL --> [*]
    UNKNOWN --> [*]
```

Rules: transitions out of RUNNING/CANCELLED/TIMED_OUT always include process-tree cleanup proof;
`SUCCEEDED` requires a ValidationReport, not a worker claim; `BLOCKED` carries a policy reason code;
`UNKNOWN` is a first-class truthful outcome, never collapsed into `succeeded` or `failed`.

## 3. Attempt lifecycle

`created → policy_checked → dispatched → observed → validated → adjudicated → accepted|rejected`
with human acceptance required before any integration/merge action (charter §6.3). Idempotency:
each dispatch carries an idempotency key (attempt id); re-dispatch of the same key is refused
unless the previous instance reached a terminal state and was reaped.

## 4. Retention and recovery

Event logs and raw stream captures are retained per config (default: session-scoped, redacted,
deletable). Restart recovery: on startup, the orchestrator scans for RUNNING-orphan attempts,
verifies process death, reaps, and marks them `unknown` with an interrupted-at timestamp — never
`succeeded`.
