# 07 — Proposed ADR Register — DRAFT / NOT RATIFIED

> All entries are proposals. None is approved. Ratification is an owner action recorded in
> `docs/decision-register.md` (untouched by this work package). ADR numbering continues
> from the existing ADR-0001..0004 in the PR head revision.

---

## P-ADR-0005 — Landlock-based filesystem allowlist inside the namespace envelope
**Status:** DRAFT / NOT RATIFIED · **Feasibility:** F1 (ABI 7 probed live on the dev host)
**Context:** SEC-1 — the namespace envelope masks only `/tmp`; workers can read the host
home and credential stores. Charter §4.1/§4.3 require enforced boundaries for unattended
execution. Docker daemon unavailable; bwrap/podman absent.
**Options:** (1) Landlock ruleset applied by jail-init (zero deps, kernel ≥5.13);
(2) bwrap (install prerequisite); (3) rootless Podman (heavier); (4) VM/remote (out of MVP);
(5) current envelope without FS layer (fails Charter for real agents).
**Recommendation:** Option 1, with canary-verified per-instance FS rules and a fail-closed
platform gate when Landlock is absent.
**Consequences:** FS confinement becomes testable in CI; small in-tree ctypes component
(~150 lines) to maintain; residuals (kernel escapes, TOCTOU on open fds) documented;
Profiles B/C/D gated on this ADR.
**Owner decision required:** ratify as the FS enforcement mechanism; accept documented
residuals; approve fallback ordering (bwrap → podman → "profile unavailable").

## P-ADR-0006 — Execution profiles with capability-scoped gates
**Status:** DRAFT / NOT RATIFIED
**Context:** audit findings apply to different capabilities; the project must progress
without fictional security labels (planning brief §3).
**Decision proposed:** adopt Profiles A–D (`02`), with C disabled until verified and D
deferred; mandatory per-profile user-visible labels; anti-mislabeling rule for records.
**Consequences:** Charter [HARD] §4.1 is honored by *restriction* (unattended real-agent
dispatch unavailable) rather than by weakening; product scope for the MVP is explicit.
**Owner decision required:** accept the narrowed first-release scope; confirm Profile B
is acceptable as attended-only convenience isolation.

## P-ADR-0007 — Canonical identity model and envelope-produced security evidence
**Status:** DRAFT / NOT RATIFIED
**Context:** SEC-5/SEC-6/ARC-6 — caller-asserted isolation state, self-seeded evidence,
three divergent fingerprints for one configuration.
**Decision proposed:** five identities (`aid/pid/spid/cfg/att`) per `04` §1; only
observing components record evidence; policy consumes observed verification references;
evidence never transfers across identities/profiles/platforms; STALE is a computed verdict
(identity mismatch or UTC-correct TTL).
**Consequences:** eliminates seeded-evidence tests-as-prod; fingerprint fragmentation
becomes explicit (deny/allow profiles are genuinely different identities); migration of
the three historical fingerprints documented.
**Owner decision required:** none beyond P-ADR-0006 ratification; register notes
compatibility with Charter §5.3.

## P-ADR-0008 — Non-exposure credential model and raw-output policy
**Status:** DRAFT / NOT RATIFIED
**Context:** SEC-3/SEC-7 — sentinel-only redaction; env allowlist gaps; real risk is
file/credential *exposure*, which redaction cannot fix.
**Decision proposed:** workers receive no credentials in any supported profile; no
home/config mounts; raw output capture off by default (opt-in with budget/TTL/purge);
redaction claims limited to structural classes; no generic secret-detection claim.
**Consequences:** honest audit guarantees; explicit limitation text in `05` §4.
**Owner decision required:** confirm retention defaults (Q-3); confirm no authenticated
agent usage until Q-2 is answered.

## P-ADR-0009 — Network posture: deny-by-default; unrestricted net-allow retired; Profile D deferred
**Status:** DRAFT / NOT RATIFIED
**Context:** SEC-4/SEC-9 — the shipped `net-allow` profile permits host-wide egress;
destination-scoped enforcement is F2/F3 (proxy + namespace plumbing).
**Decision proposed:** all supported profiles network-denied (netns + Landlock TCP +
completed canaries); `net-allow` survives only as an internal attended diagnostics mode
labeled "unrestricted host egress"; Profile D deferred until proxy-mediated enforcement
passes `05` §3 NW-6..9.
**Consequences:** live agents that require egress cannot run unattended until Profile D;
attended diagnostics keep working with explicit labeling.
**Owner decision required:** accept deferral; confirm the attended diagnostics mode's
residual risk; set budget/ToS posture (Q-4/Q-2) before any Profile D work.

## P-ADR-0010 — Per-adapter tool-permission support contract
**Status:** DRAFT / NOT RATIFIED
**Context:** SEC-2 — no permission configuration in the adapter; agent-side permission
systems are supplementary, not security boundaries.
**Decision proposed:** `03` §8 contract (deny-by-default injected policy, headless `ask`
semantics resolved or forced to `deny`, artifact-checked adversarial probes, identity-bound
per version); adapters failing the contract are unsupported in B/C at that version.
**Consequences:** adapter independence preserved (no core coupling to OpenCode); honest
per-version support matrix.
**Owner decision required:** accept "unsupported adapter/version" as a possible outcome
for the first live agent if EXP-2 fails.

## G-1 — Governance decision proposal: PR #1 commit/push authorization (PROC-1)
**Status:** DRAFT / NOT RATIFIED — **owner decision required**
**Context:** PR #1 exists (single commit authored by the agent identity; pushed to
`vibe/delegate-foundation-81a544`; draft PR opened). The project's own recorded working
rule (master roadmap §0; D-011) prohibits commits/pushes without separate authorization.
A claimed explicit authorization (A-2 in `assumptions-and-blockers.md`) cannot be verified
from repository or GitHub evidence.
**Options:**
  1. Owner ratifies the push retroactively and records it in the decision register →
     PR #1 review proceeds on its merits (with the audit findings attached).
  2. Owner does not ratify → PR #1 is closed without merge; the work is re-delivered as a
     fresh, explicitly authorized branch/PR (content can be reused).
  3. Owner records a forward-looking rule: agent-delivered branches are permitted with a
     per-delivery authorization, recorded at push time.
**Recommendation:** Option 1 or 3, decided explicitly; in all cases the decision-register
entry must name the authorizing instruction and date. Until recorded, **PR #1 is not
merged** (this matches the audit's DO_NOT_MERGE recommendation and the disposition
`DEFER_WITH_EXPLICIT_SCOPE_LIMIT` in `01`).
**Consequences of choosing otherwise:** merging without a recorded decision would leave a
standing contradiction between D-011 and observed practice — the exact failure mode the
Charter's change-control section exists to prevent.

---

## Cross-cutting note

No entry above amends the Charter or the existing decision register. P-ADR-0006 (profiles)
and P-ADR-0009 (network posture) *operationalize* existing Charter [HARD] invariants; if
the owner instead wishes to weaken any [HARD] invariant, Charter §8 requires an explicit
recorded decision — and the recommendation of this work package is against that in every
case where a restriction alternative exists.
