# DeleGATE Charter

> **Status: PROPOSED — awaiting owner review.**
> This document is referenced by `README.md` but was never committed to the repository.
> It is reconstructed here as a draft from the README's stated principles, roadmap, and
> direction. Until the owner accepts it, treat every normative statement in it as
> *proposed*, not *accepted*. Constraints marked **[HARD]** below are the minimal set
> required to keep the project's stated safety posture intact; they should be treated
> as binding for all engineering work in the interim.

## 1. Vision

DeleGATE — Discover · Evaluate · Leverage · Execute — is a capability-driven platform
for discovering, evaluating, and orchestrating AI coding agents. It makes multi-agent
software engineering measurable, reliable, and repeatable: understand what each agent
can actually do, select the right agent for each task, coordinate parallel work, and
verify the results before anything is integrated.

## 2. Scope

DeleGATE is a local-first orchestration layer that sits above agent CLIs and runtimes.
It does not replace any agent, model, or IDE. It is a role, not a product lock-in:
any compliant agent CLI can be onboarded as a worker, and the orchestrator role is
not permanently bound to one product.

### In scope
- Agent CLI discovery, onboarding, and capability profiling with evidence.
- Task intake, bounded decomposition (user-authored stages), and dependency graphs.
- Delegation of bounded work to single or multiple workers (same-agent N-way and
  heterogeneous), with isolated workspaces and enforced execution boundaries.
- Objective validation, optional advisory review, explicit human acceptance.
- Reproducible comparison/benchmarking of agent configurations.
- Deterministic policy enforcement, audit trails, safe defaults.

### Out of scope (explicit non-goals)
- Permanent role assignment ("X is the implementer, Y is the reviewer").
- Unattended autonomous execution without verified isolation and current evidence.
- Any staging, committing, pushing, publishing, or deployment without explicit user
  authorization for that specific action.
- Trusting agent self-reports, exit codes, or prompt text as proof of success or as
  a security boundary.

## 3. Architectural boundaries [HARD]

1. **The orchestrator is a role.** Claude Code is the initial orchestrator for
   experiments, not a permanent architectural dependency.
2. **Agent adapters and runtime adapters are distinct components.** An adapter that
   knows a CLI's protocol must not own process supervision, workspace management,
   or isolation.
3. **Workspace/repository isolation is not execution sandboxing.** A Git worktree,
   working directory, prompt instruction, skill, or terminal pane is not a security
   boundary.
4. **Model/provider identity is separate from the agent wrapper.** Agent, model,
   provider, account/quota context, and runtime are recorded separately.
5. **The deterministic policy service is authoritative.** No LLM, worker, skill,
   plugin, router, or selector may override it. It runs independently of selection.
6. **The capability/evidence registry is separate from selection.** Selection is
   task- and stage-dependent, supports manual pinning and override, and consumes
   evidence; it never grants permissions.

## 4. Security principles [HARD]

1. **T0/T1 unattended execution requires enforced and verified security boundaries.**
   Detection and monitoring are supplementary, never substitutes.
2. **Fail closed.** If required isolation is unavailable, cannot be verified, silently
   falls back, or fails a canary, refuse the corresponding unattended dispatch.
3. **Default deny, least privilege.** No network without explicit narrow policy; no
   wholesale environment or credential inheritance; no broad host mounts.
4. **Worker output is untrusted data.** A "done" message or exit code alone is not
   proof of success; terminal outcomes are adjudicated from evidence.
5. **No auto-approval** of anything outside the pre-authorized scope.
6. **Secret hygiene.** No secret values or secret-derived metadata (fragments, hashes,
   paths, line numbers, type labels) in logs, events, fingerprints, profiles, reports,
   or deletion tombstones.
7. **Extensions, MCP servers, plugins, hooks, and skills are untrusted** and must be
   contained; nothing arbitrary is loaded into a worker without review.

## 5. Evidence principles

1. Missing evidence is **Unknown** — neither proof of support nor of non-support.
2. Distinguish evidence levels: `Verified`, `Observed`, `Declared`, `Inferred`,
   `Unknown`, `Contradicted`.
3. Capability claims are tied to an exact **configuration fingerprint** (agent version,
   model/effort, permission policy, isolation backend, runtime, OS) and become stale
   when a relevant dimension changes. Fresh quality evidence never refreshes stale
   security evidence.
4. A configuration is **supported** only when its acceptance tests pass. Everything
   else is marked unsupported or unverified.
5. No task-quality ranking may be inferred from documentation alone.

## 6. Operational principles

1. Bounded autonomy: every worker has an explicit scope, budget, and deadline.
2. Deterministic validation (build, tests, lint, diff checks) precedes subjective review.
3. Human review and explicit acceptance are required for consequential changes.
4. Every operation has an explicit lifecycle and truthful terminal outcome
   (`succeeded`, `failed`, `blocked`, `partial`, `cancelled`, `timed_out`, `unknown`).
5. Auditability: correlation across task, attempt, worker, agent, process, runtime,
   workspace, isolation instance, and evaluation.
6. Prefer the smallest modular architecture that meets the goals; no premature
   distribution into services.

## 7. Licensing

DeleGATE is Apache-2.0. Third-party code or dependencies may only be adopted after a
recorded license-compatibility, security, and maintenance review. Never copy code of
unknown or incompatible license.

## 8. Change control

Charter constraints **[HARD]** may only be superseded by an explicit, recorded owner
decision in `docs/decision-register.md`. Everything else may evolve via ADRs.
