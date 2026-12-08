# Phase 1 — Final Cross-Track Synthesis

**Date:** 2026-12-08 · Inputs: Track A/B/C syntheses in this directory; Phase 0 baseline; environment inventory.

## 1. Cross-track resolution

| Question | Resolution | Basis |
|---|---|---|
| Agent adapter vs runtime adapter vs workspace provisioner vs isolation envelope vs policy service | Five distinct components; adapter owns protocol only; runtime owns process tree; provisioner owns worktrees; envelope owns enforced boundaries and is the only component that can grant "isolation verified"; policy owns authorization and is consulted before dispatch and privileged actions | A §4 (sandbox non-verifiability), B §4 (no surveyed project offers verified isolation), charter §3 |
| Orchestration security requirements | Fail-closed verified envelope + deterministic policy + artifact-based outcome adjudication; agent sandboxes recorded as declared/unverified secondary evidence | A §5 (exit-0-without-work bugs), C §2 |
| Operational eligibility vs task quality | Strictly staged: operational probes (C §2) gate candidacy; quality scores only rank already-eligible candidates | C §1, charter §5.5 |
| Manual vs rules vs model selection | Manual + deterministic rules are the product; model selector is an optional, default-off experiment behind the regret-evaluation protocol (C §4) | D-008 |
| Fingerprints & freshness | Fingerprint = agent version/digest + model/effort + invocation mode + permission policy + isolation backend + runtime + OS/kernel + loaded extensions + auth class; any dimension change invalidates affected evidence; quality never refreshes security evidence | A §3 dimensions, charter §5.3 |
| Reuse vs reimplementation | Reimplement well-understood patterns (worktrees, state machines, status channels); no framework dependency now (B §5) | §13 adoption records |
| Portability | Linux is the verified target of this environment; WSL2/macOS untested → declared-unsupported until acceptance tests pass | Env inventory, D-010 |
| Candidate status | Claude Code / Codex / agy / OpenCode / Copilot: documentary-only, unverified operationally; Herdr: supervision-layer candidate, not isolation; 8 named projects Unknown | A/B syntheses, gap register |

## 2. Architecture options (2 presented, no forced winner)

**Option 1 — Modular monolith, Python, local-first (recommended baseline).**
One process, layered modules: `policy` → `orchestrator` → (`selector`, `registry`) → `runtime` (supervisor) → `adapters` / `workspace` / `isolation`. Persistence = files + SQLite if needed. Pros: smallest surface, easiest audit, matches greenfield repo and this host (stdlib `subprocess`, user namespaces). Cons: concurrency limits of one process (acceptable at MVP scale); single-language adapters. Assumptions: workload ≤ dozens of workers; Linux-first.

**Option 2 — Control plane + per-worker runner processes (same language).**
A coordinator daemon spawns each worker inside a dedicated runner process that installs the isolation profile before exec. Pros: stronger blast-radius separation, crash isolation per worker, natural path to remote runtimes later. Cons: more moving parts, IPC contract needed, harder to audit at MVP. Suitable when real-agent concurrency (Phase 5+) shows monolith contention.

**Option 3 (noted, not recommended now) — Agent-framework-based** (LangGraph-class): rejected per Track B licensing/footprint/layer analysis; revisit only if workflow complexity outgrows a DAG engine.

Both Option 1 and 2 preserve the five-component boundary; Option 1 can evolve into Option 2 without contract changes because the runtime/isolation interfaces are process-shaped from day one (ADR-0002).

## 3. Decision-register mapping

Reviewed all rows of `docs/decision-register.md` (PROPOSED). D-001..D-014 remain PROPOSED pending
owner acceptance (blocker B-3); none were contradicted by research. Research **strengthens** D-005
(fail-closed), D-007, D-008, D-012 (named upstream failure modes), D-014 (`--bare` precedent). New
proposals arising: **P-1** record per-agent ToS/auth posture in adapter metadata (from A §7.5);
**P-2** treat non-interactive auto-approval semantics (OpenCode) as requiring post-hoc artifact
verification in the adapter (from A §5.1). These are recorded as proposals, not accepted decisions.

## 4. Feasibility verdict

Building DeleGATE as chartered is feasible on this platform with a stdlib-plus-narrow-dependency
Python implementation. The critical path to *real* agent support runs through external blockers
B-1/B-2 (install + authorize ≥1 CLI). Everything else — policy, supervision, isolation (namespace
profile), workspaces, evidence model, mock-driven tests — is achievable now.

## 5. What Phase 1 establishes / leaves open

Established: candidate invocation surfaces and risk posture; five-component architecture; selection
hierarchy; evaluation methodology; honest support boundaries. Open: operational verification of all
agents (blocked); charter acceptance; eight Unverified projects; platform expansion.
