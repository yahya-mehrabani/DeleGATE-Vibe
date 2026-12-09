# Architecture Overview

**Status:** proposed per PROPOSED charter (blocker B-3) · **ADR refs:** ADR-0001, ADR-0002, ADR-0003

## 1. Shape

DeleGATE is a **local-first modular monolith** (Phase 1 Option 1): one Python process, layered
modules, file-based persistence, stdlib-first dependencies. Component boundaries are drawn so the
monolith can evolve into a control-plane + per-worker-runner shape (Option 2) without contract
changes, because the runtime and isolation interfaces are process-shaped from the start.

```mermaid
flowchart TB
    subgraph User["User / Host session"]
        U[Task intake · pins · approvals]
    end
    subgraph Core["DeleGATE process (trusted)"]
        ORCH[Orchestrator\nstage DAG · attempts]
        SEL[Selector\nmanual pin → rules → optional model]
        REG[Capability registry\nevidence + fingerprints]
        VAL[Validator\nobjective checks]
        POL[Policy service\ndeterministic, authoritative]
        SUP[Runtime supervisor\nspawn · stream · kill · reap]
        WS[Workspace provisioner\nworktrees]
        ISO[Isolation envelope\nverify → canary → run]
        ADP[Agent adapters\nper-CLI protocol]
        AUD[Audit/event log\nredacted]
    end
    subgraph Envelope["Isolated worker context (untrusted)"]
        W[Worker process: agent CLI or mock]
        WT[(Per-worker worktree)]
    end
    U --> ORCH
    ORCH --> SEL --> REG
    ORCH --> POL
    POL -->|authorize| SUP
    SUP --> ADP
    SUP --> WS
    POL -->|verify gate| ISO
    ISO --> SUP
    SUP --> W
    WS --> WT
    W --> WT
    SUP --> AUD
    ORCH --> VAL --> AUD
```

## 2. Trust boundaries

1. **DeleGATE process ↔ worker process.** The only hard boundary. Everything a worker emits —
   stdout, stderr, JSON events, files in its worktree, declared status — is untrusted data.
2. **User ↔ orchestrator.** Pins, approvals, and accept/reject decisions are authoritative inputs;
   nothing else may approve privileged actions.
3. **Policy ↔ everything.** Selection, adapters, and workers may *request*; only the policy service
   *authorizes*. It is deterministic and has no LLM in its path.
4. **Registry ↔ selection.** Selection reads evidence; it cannot write or upgrade evidence levels.

## 3. Design rules (traceable)

| Rule | Source |
|---|---|
| Exit code / self-report never adjudicates success | charter §4.4; Track A exit-0 failure modes |
| Unattended dispatch requires envelope verification + current security evidence | charter §4.1–4.2; D-005 |
| Silent fallback to weaker isolation is prohibited | charter §4.2 |
| Adapters contain no policy logic and cannot widen permissions | charter §3.5 |
| One event schema for all workers (mock included) | contracts C-002 |
| No network by default inside the envelope; egress only via explicit policy | charter §4.3 |

## 4. What is deliberately not in this phase

Persistence layers beyond JSON event logs, remote/queued runtimes, web UI, multi-host operation,
model selector (design reserved behind flag, default off).
