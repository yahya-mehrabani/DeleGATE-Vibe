# 06 — Implementation Roadmap and Backlog — DRAFT / NOT RATIFIED

> Planning only — no item is implemented by this work package. Each item: ID, priority,
> stage, problem/evidence, approach, feasibility, dependencies, acceptance criteria,
> test evidence, complexity, blocked capability, fallback.

**Stages:** 0 governance/scope · 1 correctness & trust chain · 2 minimum enforceable local
runtime · 3 agent tool permissions & credentials · 4 network-enabled (optional/deferred) ·
5 verification & release gates.

**Groups:** G1 mock/development MVP · G2 attended real-agent · G3 unattended local ·
G4 network-enabled unattended · G5 limited release/packaging · G6 deferrable.

---

## Stage 0 — Governance and scope

**R-1 (P0, S0, G1).** Ratify profile model and MVP scope.
Approach: owner reviews `02`/`07`; record decisions in the decision register (by owner, not
by this package). Feasibility n/a. Deps: none. Acceptance: recorded owner decision.
Blocked capability: none (enables all others). Fallback: without ratification, engineering
proceeds on Profile A only. Complexity: Small.

**R-2 (P0, S0, G2).** Resolve PROC-1 authorization record.
Approach: owner decision proposal `07` §G-1 (ratify / request PR rewrite / re-authorize).
Acceptance: decision-register entry. Blocked: **merge of PR #1** only. Complexity: Small.

## Stage 1 — Correctness and trust-chain fixes (all F1, no new infra)

**R-3 (P0, S1, G1).** Verify-then-policy; observed state in policy request (SEC-5).
Approach: `run_stage`/benchmark call `envelope.verified_instance()` first; pass instance
reference; policy validates `state_source`. Acceptance: EV-4. Complexity: Small.
Blocks: credibility of all profiles.

**R-4 (P0, S1, G1).** Resource release on all paths; per-stage failure capture (ARC-1/-2).
Approach: `try/finally` release; `run_plan` captures per-stage exceptions into `failed`
StageResults. Acceptance: OR-1/OR-2. Complexity: Small.

**R-5 (P0, S1, G1).** Envelope emits `security.isolation_verified`; remove seeding from
scripts/tests-as-prod (SEC-6). Acceptance: EV-1. Complexity: Small–Medium.

**R-6 (P0, S1, G1).** Canonical identity model + shared fingerprint function (ARC-6).
Approach: `04` §1; single `identity.py`; orchestrator/diagnostics/benchmark all call it.
Acceptance: EV-8. Complexity: Medium.

**R-7 (P0, S1, G1).** UTC-correct freshness (SEC-8); decision persistence (C-003 v2);
global `seq` (ARC-9); per-probe supervisor instances (ARC-5). Acceptance: EV-5, CR-5, OR-5.
Complexity: Small.

**R-8 (P1, S1, G1).** Wire WorkspaceProvisioner into `run_stage`; release hooks (ARC-3).
Acceptance: OR-4. Complexity: Medium. Fallback: narrow C-004 contract explicitly to
"directory workspaces" and document (requires owner-visible doc change).

**R-9 (P1, S1, G1).** Raw-output-off-by-default + retention policy (SEC-3). Acceptance:
CR-3/CR-4. Complexity: Medium.

**R-10 (P1, S1, G1).** Env allowlist tightening (SEC-7): drop host `TMPDIR`/`XDG_*`
inheritance; envelope sets provisioned XDG paths; keep minimal `PATH`. Acceptance: CR-1.
Complexity: Small. Blocks: G2.

**R-11 (P1, S1, G1).** Network canary completion (SEC-9): external IPv4/IPv6/DNS deny
canaries + allow-mode counterparts. Acceptance: NW-1..4. Complexity: Small.

**R-12 (P1, S1, G1).** Selection consumes evidence (ARC-4) — eligibility filter only.
Acceptance: EV-6. Complexity: Small.

**R-13 (P2, S1, G1).** Policy construction rule + grants context (ARC-7/ARC-8 groundwork;
C-009). Acceptance: EV-7, TP-5. Complexity: Medium.

## Stage 2 — Minimum viable enforceable local runtime (Landlock)

**R-14 (P0, S2, G2/G3).** Landlock FS allowlist layer + jail-init + per-instance FS
canaries (SEC-1). Approach: `03` §4; stdlib ctypes; fail-closed ABI probe at startup.
Acceptance: FS-1..10. Test evidence: adversarial suite in CI (E1) + E2 run.
Feasibility: F1 (ABI 7 probed live). Complexity: **Large**. Blocks: G2, G3.
Fallbacks: (a) bwrap backend (F2, install prerequisite); (b) rootless Podman (F3);
(c) if neither: Profiles B/C remain unavailable; Profile A continues; limitation surfaced
per `02` §6. Never a silent downgrade.

**R-15 (P1, S2, G2/G3).** Landlock TCP deny layer (ABI≥4) as defense in depth.
Acceptance: NW-5. Complexity: Small–Medium. Fallback: on ABI<4 hosts, netns is mandatory
and `landlock_tcp=absent` recorded (`02` §5).

**R-16 (P1, S2, G3).** Experiments: EXP-1 fresh `/proc` inside userns (else Landlock
`/proc`-scoped rules; residual recorded); EXP-3 WSL2 acceptance run; EXP-4 nftables-in-netns
feasibility (feeds Stage 4 only). Feasibility: FU→resolved by experiment. Complexity: Medium.
Outcome recorded in platform matrix (`02` §5).

## Stage 3 — Agent tool permissions and credentials

**R-17 (P0, S3, G2).** OpenCode permission contract (SEC-2): adapter generates
deny-by-default `OPENCODE_PERMISSION` (v2 rules: `shell` deny-all + explicit allowlist,
`external_directory` deny, `webfetch` deny); identity-bound to adapter contract version.
Acceptance: TP-1/TP-2. Feasibility: F1 (docs verified; live probe required). Complexity:
Medium. Blocks: G2. Fallback: if v2.4.6 cannot honor config-injected permissions in
headless mode (EXP-2), OpenCode is **unsupported in B/C** until a version that can; mock
development unaffected.

**R-18 (P1, S3, G2).** Adversarial real-agent probe set added to diagnostics
(denied-tool attempt, external-directory attempt), artifact-checked, evidence-recorded
per adapter version. Acceptance: TP-1..3 recorded runs. Complexity: Medium.

**R-19 (P2, S3, G2).** Adapter support contract documentation per adapter/version;
unsupported combos reported at selection time. Complexity: Small.

## Stage 4 — Network-enabled unattended (optional, deferred)

**R-20 (P3, S4, G4).** Profile D enforcement design + implementation: CONNECT proxy in
namespace, DNS via proxy, range blocks, per-domain grants, bypass canaries (SEC-4).
Feasibility: F2/F3. **Deferred** — the product ships network-denied. Acceptance: NW-6..9.
Complexity: **Very Large**. Fallback: Profile D stays disabled (explicit, user-visible);
`net-allow` retained only as an internal attended diagnostics mode, labeled "unrestricted
host egress" in every record.

## Stage 5 — Verification and release gates

**R-21 (P0, S5, G1).** CI: userns+Landlock-capable runner; record full suite incl.
adversarial tests; live-agent job optional/recorded. Acceptance: `05` §8 profile gates.
Feasibility: F1/F2 (runner choice). Complexity: Medium. Blocks: G3, G5.

**R-22 (P2, S5, G5).** Packaging + minimal user-facing CLI (`delegate run/grant/evidence`)
with profile labeling strings (`02` §6). Complexity: Medium/Large. Blocks: G5.

**R-23 (P2, S5, G5).** Doc accuracy fixes: 5 live tests not 6; ledger T-201 deliverable
(`lifecycle-and-state-machines.md`) written or claim removed; corrected counts.
Complexity: Small.

**R-24 (P2, S5, G3).** Per-(cfg × platform) acceptance-run harness producing the
"supported configuration" evidence table. Complexity: Medium.

## Group summaries (dependency-ordered milestones)

1. **M1 — Trust chain (R-3..R-13):** Profile A product complete, honestly labeled; no
   seeded evidence anywhere. *Deliverable: useful dev tool + green CI.*
2. **M2 — Enforceable boundary (R-14..R-16):** Landlock layer verified; Profiles B/C
   technically open on supported hosts. *Gate: FS/NW/PR adversarial suites green.*
3. **M3 — Attended live agent (R-17..R-19):** OpenCode supported in B under its verified
   contract. *Gate: TP-1..3 recorded.*
4. **M4 — Unattended (R-21, R-24):** Profile C enabled per platform after evidence table.
5. **M5 — Release (R-22, R-23):** packaged, CLI, honest profile labels.
6. **M6 — Network (R-20):** only after M5 and only with NW-6..9 evidence.

**No item is an unbounded blocker:** the only true foundational dependency of the selected
MVP is Stage 1 (R-3..R-13), all F1/Small–Medium. Landlock (R-14) gates real-agent profiles
only; its proven fallback path keeps the project unblocked if it proves infeasible on a
target platform.
