# DeleGATE Security Remediation Architecture — DRAFT / NOT RATIFIED

> **Status: PROPOSED / DRAFT — NOT RATIFIED.** These documents are design-only. They do not
> modify source code, do not implement controls, and do not amend the Charter or Decision
> Register. Nothing here is ratified policy until the owner records an explicit decision in
> `docs/decision-register.md` (which this work package does not touch).
>
> **Basis:** Independent audit of PR #1 head `731406e10defaad2543a1a42600639bbe9c36c56`
> (branch `vibe/delegate-foundation-81a544`, base `main @ 301431e` in
> `yahya-mehrabani/DeleGATE-Vibe`). The audit's material findings were revalidated against
> that exact revision before being dispositioned; revalidation evidence is cited in
> `01-audit-finding-disposition.md`.
>
> **Note on repository naming:** the request referenced `DeleGATE/pull/1`; the actual PR
> lives in `DeleGATE-Vibe`. PR #1 was confirmed OPEN/draft at head `731406e1` during this
> planning session.

## 1. Recommended MVP scope (first deliverable)

**Profile A (Mock/Development) + the corrected trust chain, shipped as an honestly labeled
developer tool** — orchestration, DAG, policy gate, adjudication, evidence registry,
diagnostics harness, benchmark harness, and a workspace provisioner that is actually wired
into orchestration. Real agents are **not** dispatched unattended in the MVP. One agent
adapter (OpenCode) may run **attended only** (Profile B) once the Stage-2/3 gates pass.

Explicitly **out of MVP scope**: unattended real-agent execution (Profile C), any
network-enabled unattended execution (Profile D), cross-family agent comparison, model-based
selection (deferred, per existing D-008), packaging beyond a minimal venv/CLI entry point.

## 2. Recommended security profiles

| Profile | Real agent? | Human | Enforced boundary | Status |
|---|---|---|---|---|
| **A — Mock/Development** | No (deterministic workers) | n/a | Envelope used where the host supports it; **never presented as containment proof** | Available immediately |
| **B — Attended Local** | Yes (OpenCode first) | User attends every dispatch | userns + Landlock FS allowlist + env allowlist + netns deny + agent-side deny-by-default permissions; **not a security boundary against a determined adversary — labeled "attended convenience isolation"** | After ST-2/ST-3 gates (see `06`) |
| **C — Enforced Local Unattended** | Yes | Plan-level only, no per-dispatch | Profile B boundary + full verified evidence chain + per-(config,platform) acceptance tests; fails closed if any canary fails or Landlock is unavailable | After Stage-2/5 gates |
| **D — Network-enabled Unattended** | Yes | Plan-level | Profile C + proxy-mediated destination allowlist, private/link-local/metadata range blocking, controlled DNS | **DEFERRED** — not implementable reliably in the first release; netns-deny ships instead |

Full matrix and threat boundaries: `02-execution-profiles-and-threat-boundaries.md`.

## 3. Default architecture path (recommended)

**Keep the existing unprivileged user-namespace envelope as the base and add a Landlock
allowlist layer as the filesystem boundary.**

- Landlock ABI **7** was probed live on the development host (kernel 6.18.62, Debian 13)
  via direct syscalls with zero dependencies and zero privileges — filesystem
  confinement (ABI ≥1), TCP connect/bind restriction (ABI ≥4), and ioctl restriction
  (ABI ≥5) are all available.
- This converts SEC-1 from "impossible without containers" (F3/F4) into **F1: feasible
  with the current stack** — a small stdlib (`ctypes`) jail-init applies a ruleset that
  allowlists only the workspace, provisioned state, and narrow read-only system paths,
  before `exec` of the worker.
- `bwrap`, `podman`, `slirp4netns`, `pasta` are **not installed**; Docker CLI exists but
  its daemon is **not running**. These remain fallback backends (F2/F3), not the default.
- Network stays **deny-by-default via the network namespace**; Landlock TCP-deny is added
  as belt-and-braces so that a netns misconfiguration cannot silently open egress
  (fixes SEC-9's asymmetric coverage).

Primary path, fallbacks, and the required comparison of options are in
`03-target-security-architecture.md` §6.

## 4. What can be built immediately (no blocked prerequisites)

- All Stage-1 trust-chain fixes (SEC-5/6/8, ARC-1..ARC-6, ARC-9): verify-then-policy,
  `finally`-released policy slots, per-stage failure capture, provisioner wiring,
  canonical fingerprints, envelope-produced evidence, UTC-correct freshness, per-probe
  supervisor instances, global event sequence. All F1, bounded, no new infrastructure.
- Redaction/retention redesign (SEC-3): raw output capture **off by default**; structured
  redaction classes; honest statement that no generic secret detector is claimed.
- Diagnostics probes extended to **verify** (not just observe): Landlock boundary canaries,
  external-egress-deny canary, tool-permission behavior probes.
- The full Profile A product and its acceptance suite.

## 5. What is deferred or disabled until a control is verified

| Capability | Status | Blocking control | Re-enable evidence |
|---|---|---|---|
| Unattended real-agent dispatch (Profile C) | **Disabled** | Verified FS/process/credential boundary + evidence chain (SEC-1/2/6) | Acceptance suite per config+platform in `05` |
| Network-enabled unattended (Profile D) | **Deferred** | Destination-scoped egress enforcement (SEC-4) | Proxy policy tests incl. direct-IP/DNS/IPv6/metadata bypass cases |
| Unrestricted `net-allow` profile as shipped in PR #1 | **Retired** | Same as above | n/a — replaced by deferred Profile D design |
| Git push / publish / deploy by workers | **Unavailable by construction** | Capability withholding (no credentials, no network) | n/a — remains unavailable in all profiles for MVP |
| Raw output persistence | **Off by default** | Retention/redaction policy (SEC-3) | Approved policy + tests |

## 6. Top dependencies and unresolved owner decisions

1. **Owner decision (governance):** ratify the disposition of the PR #1 commit/push
   authorization question (PROC-1) — a proposed owner decision is drafted in `07`, §G-1.
   This does not block engineering, but it blocks merging PR #1 as-is.
2. **Owner ratification of Charter/Decision Register/ADRs** (existing blocker B-3).
3. **Owner confirmation of budget/ToS posture** (existing Q-2/Q-4) before any Profile D work.
4. **Experiment EXP-1** (fresh `/proc` mount inside the userns) — resolves whether host
   process enumeration is a residual risk or fully closed; see `01` SEC-1 note and `06` R-14.
5. **OpenCode v2.4.6 permission semantics under headless `run`** — verified only against
   current official documentation (`opencode.ai/docs/permissions`); a live probe (existing
   Phase-4 harness) must confirm deny behavior before Profile B opens.

## 7. What this is not

This is a proposal. No document here implements a control, verifies a control, or changes
the meaning of any Charter [HARD] invariant. Where the audit found a property not actually
enforced (SEC-1..SEC-4), the affected capability is **restricted or disabled** in the
recommendation rather than relabeled; where a control is unavailable, an alternative
(Landlock) or an honest scope reduction (Profile D deferral) is proposed.

## Document index

| File | Content |
|---|---|
| `01-audit-finding-disposition.md` | Revalidated findings → dispositions, feasibility classes |
| `02-execution-profiles-and-threat-boundaries.md` | Profile matrix, trust boundaries, support matrix |
| `03-target-security-architecture.md` | Component responsibilities, enforcement points, backend comparison |
| `04-proposed-contracts-and-evidence-model.md` | Canonical identities, evidence lifecycle, policy/approval contracts |
| `05-acceptance-and-verification-plan.md` | Test matrix, negative/boundary tests, CI feasibility |
| `06-implementation-roadmap-and-backlog.md` | Staged work items with gates and fallbacks |
| `07-proposed-adr-register.md` | Proposed ADRs (DRAFT / NOT RATIFIED) |
