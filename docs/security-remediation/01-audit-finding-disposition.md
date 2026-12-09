# 01 — Audit Finding Disposition — DRAFT / NOT RATIFIED

> Findings from the independent audit of PR #1 head `731406e10defaad2543a1a42600639bbe9c36c56`.
> Each finding was revalidated against that revision (the reconstructed PR diff under
> `/tmp/delegate-audit/pr-tree/` during the audit/planning sessions) before disposition.
> Line references are to the new files at that commit. Feasibility classes: F1 (current
> stack), F2 (bounded dependency/backend), F3 (platform/operational prerequisite),
> F4 (not practical), FU (unknown — experiment defined).
>
> Live environment probes performed during planning (read-only, non-mutating):
> Debian 13, kernel 6.18.62; unprivileged `unshare --user --map-root-user --mount --pid --ipc`
> **works**; **Landlock ABI 7 present** (fs + TCP + ioctl restriction); `bwrap`/`podman`/
> `slirp4netns`/`pasta` absent; Docker CLI present but **daemon not running**;
> `max_user_namespaces=7858`.

## Security findings

### SEC-1 — Filesystem confinement incomplete (worker can read host home)
- **Revalidation:** CONFIRMED. `delegate/isolation.py:8-11` documents the partial boundary;
  `WRAPPER_BODY` (isolation.py:31-34) mounts tmpfs **only** over `/tmp`; `UNSHARE_BASE`
  (isolation.py:24-31) has no pivot_root, no bind-mount allowlist, no read-only remounts.
  A worker can read everything the host user can read except masked `/tmp`.
- **Root cause:** the envelope treated the mount namespace as "isolation" while actually
  only masking `/tmp`; no allowlist-based FS restriction was implemented.
- **Severity:** HIGH. Affects Profiles B, C, D (any real-agent dispatch). Profile A unaffected
  (mock workers; and even in A the same boundary applies when enabled).
- **Feasibility:** **F1** — Landlock (unprivileged, kernel ≥5.13; ABI 7 probed live) applied
  by a jail-init inside the namespace: allowlist = workspace (rw), provisioned state (rw),
  `/usr`,`/bin`,`/lib`,`/lib64` (read+exec), `/etc/ssl`,`/etc/resolv.conf`,`/etc/hosts`,
  `/etc/alternatives` (read), `/dev/null`,`/dev/urandom`,`/dev/random` (rw where needed),
  delegated runtime dir for the agent CLI (read+exec). Everything else denied, including
  `$HOME`, `/root`, `/var`, `/run`, other users' data. Fallbacks: bwrap (F2, needs install),
  rootless Podman (F3, needs install + daemonless setup), remote runner (F3/F4, out of MVP).
- **Disposition (primary): `FIX_BEFORE_LIVE_AGENT_PROFILE`.**
  No real-agent profile (B/C/D) opens until the Landlock layer exists **and** its
  adversarial canaries pass. Profile A unaffected; mock development proceeds now.
- **Residual risk (documented, bounded):** kernel-level escapes; `/proc` semantics pending
  experiment EXP-1 (fresh proc mount inside userns; if it fails, Landlock rules deny
  `/proc` except `/proc/self` — path-based, verified by canary); TOCTOU on files the worker
  already has open. Landlock restricts *new* accesses after enforcement; that is the
  correct model for a spawned worker.

### SEC-2 — Agent tool execution without permission enforcement
- **Revalidation:** CONFIRMED as stated. `adapters_opencode.py:88-95` passes no permission
  flags; `tool_call/tool_use` events are mapped to informational events (adapters_opencode.py:15-21)
  and consumed by nothing. Correction/nuance: the project's own inventory
  (`docs/implementation/agent-inventory-opencode.md`) recorded that default mode is *not*
  auto-approve and `--auto` exists; current official docs (opencode.ai/docs/permissions,
  retrieved during planning) confirm a config-driven permission system with `allow|ask|deny`
  rules (v2: `permissions` array, last-match-wins) and an `OPENCODE_PERMISSION` environment
  JSON merged **after** every config file. The audit's framing ("no sufficiently
  demonstrated permission enforcement in the adapter/runtime path") stands: DeleGATE
  configured none of it.
- **Root cause:** adapter defined invocation only; the permission dimension was neither
  configured nor verified.
- **Severity:** HIGH for live profiles.
- **Feasibility:** **F1** for adapter-side deny-by-default (generate a task-scoped
  `OPENCODE_PERMISSION` JSON: `shell:* = deny` except an explicit allowlist, `edit:* =
  allow` scoped to the workspace, `external_directory:* = deny`, `webfetch:* = deny`
  unless Profile D). **F1** for verification: extend the Phase-4 probe harness to run an
  artifact-checked "denied tool attempt" (agent asked to run a forbidden command; the probe
  asserts it did not run). OpenCode's permission system is **agent-side** — it is a
  supplementary control; the OS envelope remains primary (matches Charter §4.1 discipline).
  Headless `ask` semantics under `opencode run` are **FU** until probed (EXP-2); therefore
  the adapter contract must use explicit `deny`, never rely on `ask` in unattended modes.
- **Disposition (primary): `FIX_BEFORE_LIVE_AGENT_PROFILE`.** Per-adapter support contract
  (see `03` §8): a live agent is Profile-B/C eligible only with a verified permission
  contract for its exact version.

### SEC-3 — Redaction is a synthetic-sentinel substring filter
- **Revalidation:** CONFIRMED. `audit.py:8` `DEFAULT_REDACTION_PATTERNS = ("SYNTH-SECRET",)`;
  test_supervisor.py:99 passes only because the mock secret contains the sentinel.
- **Root cause:** redaction was designed to prove the plumbing, not to protect data.
- **Severity:** HIGH for any real-agent dispatch; MEDIUM for mock-only.
- **Feasibility:** F1 for the honest redesign: (a) **raw output capture off by default**
  (bounded event stream only); (b) opt-in raw capture with retention budget and user-purge
  (Q-3); (c) redaction of **structural classes only** (env allowlist means credentials are
  never handed to workers in the first place — prevention first); (d) explicit statement
  that no generic secret detection is claimed. Workers in supported profiles receive no
  credentials (SEC-7), so there is little to leak; that is the actual protection.
- **Disposition (primary): `FIX_IN_MVP`.**

### SEC-4 — Network-allow profile = unrestricted host egress
- **Revalidation:** CONFIRMED. ADR-0004 states it ("worker can reach any host the host can
  reach"); canary is a single connect to `1.1.1.1:443` (isolation.py:176-186); no private
  range/metadata/DNS control.
- **Feasibility:** destination-scoped egress = **F2/F3** (HTTP(S) CONNECT proxy inside the
  namespace + namespace rules blocking direct egress; DNS pinning; TLS interception or
  domain-fronting caveats). Not MVP-realistic. Coarse port-level restriction via Landlock
  TCP (ABI 4, live-probed) is F1 but **does not scope destinations** and must not be
  labeled as such.
- **Disposition (primary): `FIX_BEFORE_NETWORK_ENABLED_PROFILE`.** The shipped
  `net-allow` profile is **retired** as a named product capability; it survives only as a
  diagnostics-internal mode for attended Profile-B probing, labeled "unrestricted host
  egress" in every dispatch record. Profile D deferred (see `02` §4).

### SEC-5 — Policy consumes caller-asserted isolation state
- **Revalidation:** CONFIRMED. `orchestrator.py:200-206` hardcodes
  `isolation_state="VERIFIED"` **before** `envelope.verified_instance()` at line 210; same
  pattern in `benchmark.py:141-150`.
- **Feasibility:** F1 — verify first, pass the observed `Verification` (or its record id)
  into the policy request; policy treats any state string not obtained from the envelope
  instance registry as invalid.
- **Disposition (primary): `FIX_IN_MVP`.**

### SEC-6 — Security evidence self-seeded / fragmented identity
- **Revalidation:** CONFIRMED. `security.isolation_verified` is recorded only at
  `scripts/run_benchmark_opencode.py:71-82` and consumed by the same process
  (benchmark.py:157,217; orchestrator.py:206). Fingerprints recomputed during the audit:
  diagnostics `cfg-178deaa2d3c90998587d64d0` (invocation_mode `headless-json`),
  benchmark/orchestrator-net-allow `cfg-803d421da2f045ffbe6a05de`, orchestrator default
  `cfg-c117a6b3adfdef1a36a48b9b` — three identities for one logical configuration.
- **Feasibility:** F1 — envelope emits evidence on successful canaries, keyed to the
  canonical identity model in `04`; seeding functions become test-only.
- **Disposition (primary): `FIX_IN_MVP`.**

### SEC-7 — Environment allowlist and credential exposure review
- **Revalidation:** CONFIRMED with scope note. Host `PATH`, `TMPDIR`, `XDG_*` are inherited
  (isolation.py:66-79); the credential filter is a key-name denylist applied only to
  adapter-added values. File-based credentials (the real risk) are a SEC-1 consequence.
- **Feasibility:** F1 — reduce host-inherited set to `PATH` (optionally rewritten),
  `LANG`, `TMPDIR` (reset to envelope tmpfs), `DELEGATE_ATTEMPT`; XDG dirs always set
  explicitly by the envelope to provisioned paths. Credential exposure to workers in
  supported profiles = **none** (no env inheritance, no home mount, no agent auth reuse —
  OpenCode runs unauthenticated/free models today; authenticated usage is Q-2-blocked).
- **Disposition (primary): `FIX_BEFORE_LIVE_AGENT_PROFILE`** (tightening is required
  before B; the underlying *design* fix is F1 and lands in Stage 1/2).

### SEC-8 — UTC freshness parsing uses `mktime`
- **Revalidation:** CONFIRMED. `diagnostics.py:92-94` parses a `...Z` timestamp with
  `time.mktime` (local-time semantics).
- **Feasibility:** F1 (`calendar.timegm`), plus a unit test with a non-UTC `TZ`.
- **Disposition (primary): `FIX_IN_MVP`.**

### SEC-9 — Net-deny canary weaker than its guarantee
- **Revalidation:** CONFIRMED. `isolation.py:168-176` asserts only loopback `127.0.0.1:1`
  failure; external egress failure is inferred, not tested; no DNS/UDP canary.
- **Feasibility:** F1 — add must-fail canaries for an external IPv4 address, an IPv6
  address, and DNS resolution; in `allow` mode add the must-succeed counterparts. Add
  Landlock TCP-deny layer (F1, live-probed) so a missing `--net` cannot silently open
  egress in `deny` mode.
- **Disposition (primary): `FIX_IN_MVP`.**

## Architecture / reliability findings

### ARC-1 — Policy slot leak on exception paths
- CONFIRMED (`orchestrator.py:207-249` release not in `finally`; same in benchmark.py:150/181).
  F1. **`FIX_IN_MVP`.**
### ARC-2 — One stage exception aborts the whole plan
- CONFIRMED (`orchestrator.py:288-295` `future.result()` propagates). F1. **`FIX_IN_MVP`.**
### ARC-3 — Orchestrator bypasses the workspace provisioner; state never cleaned
- CONFIRMED (`orchestrator.py:222-227` plain dirs; no cleanup; `workspace.py` tested but
  unwired). F1. **`FIX_IN_MVP`** (wire provisioner into `run_stage`; add release in a
  terminal-state hook; contract narrowed accordingly).
### ARC-4 — Selection ignores capability evidence
- CONFIRMED (`orchestrator.py:180-190`). F1 minimal fix: selection filters candidates by
  evidence-backed eligibility (operational profile present & not CONTRADICTED/STALE);
  still rule-based, still cannot grant permissions. **`FIX_IN_MVP`.**
### ARC-5 — Diagnostics mutates shared supervisor state
- CONFIRMED (`diagnostics.py:110,137,172,219,265`). F1 (per-probe supervisor/envelope
  instances). **`FIX_IN_MVP`.**
### ARC-6 — Fingerprint fragmentation
- CONFIRMED (three recomputed identities, above). F1 via the canonical identity model in
  `04`. **`FIX_IN_MVP`.**
### ARC-7 — Network authorization by construction
- CONFIRMED (`benchmark.py:128` self-instantiates `PolicyService(network_permitted=True)`).
  F1: policy instances are constructed only by the host application from an explicit,
  user-set authorization context; harnesses receive one. **`FIX_IN_MVP`** (construction
  rule) + `FIX_BEFORE_NETWORK_ENABLED_PROFILE` (grant semantics for Profile D).
### ARC-8 — Human accept/reject advisory
- CONFIRMED (`orchestrator.py:304-320` records only). F1 contract fix: consequential
  operations require a capability grant; in the MVP no consequential operation is
  technically possible (no credentials, no network, FS-confined), so the contract is
  enforceable by withholding. **`FIX_IN_MVP`.**
### ARC-9 — Per-stream `seq` collisions
- CONFIRMED (supervisor.py:196-206 two counters into one deque/log). F1 (single
  monotonic counter per attempt; per-stream counters retained as secondary).
  **`FIX_IN_MVP`.**

## Governance / process

### PROC-1 — PR #1 commit/push authorization record
- **Revalidation:** the PR exists (OPEN, draft, head `731406e1`, one commit authored by
  `Vibe Nuage Agent <vibe@mistral.ai>`); the project's own master roadmap §0 and D-011
  record no standing commit/push authorization; A-2 in `assumptions-and-blockers.md`
  claims an explicit owner authorization that **cannot be verified** from repository or
  GitHub evidence. Not contradicted either — unresolved.
- **Disposition (primary): `DEFER_WITH_EXPLICIT_SCOPE_LIMIT`** — engineering proceeds;
  **merging PR #1 is gated** on an explicit owner decision recorded in the decision
  register (proposed decision text in `07` §G-1). This is deliberately not treated as a
  code blocker: the diff content itself is in-scope and accurately described (with minor
  count inaccuracies: 5 live-agent tests, not 6; "43 mock tests" wrong; ledger T-201
  claims `lifecycle-and-state-machines.md`, which is absent — documentation fixes, F1,
  folded into R-16).

### Test-claim vs. definitions
- 53 test functions verified by count (4+4+6+5+8+8+14+4). Live-agent subset is **5**, not
  6 as claimed; "43 mock-path tests" matches neither 48 nor 47. No CI exists; no recorded
  execution evidence is available in the repository or on GitHub. Disposition:
  `FIX_BEFORE_RELEASE` for reproducible execution evidence (R-17).

### Release/packaging readiness
- The PR's own Phase-8 doc marks packaging and user-facing CLI **FAIL**. Disposition:
  consistent with `FIX_BEFORE_RELEASE` (R-18); does not block mock/development MVP.

### Charter [HARD] vs MVP
- Charter §4.1 (T0/T1 unattended requires enforced + verified boundaries) is **not
  weakened**; instead, unattended real-agent execution is **disabled until SEC-1/2/6
  close** (capability scoping per the planning brief §3). Charter §4.3 "no network
  without explicit narrow policy" conflicts with the shipped unrestricted `net-allow`
  profile — resolved by retiring that profile as a product capability (SEC-4 disposition)
  rather than by amending the Charter.

## Summary table

| ID | Severity | Feasibility | Primary disposition | Blocked capability |
|---|---|---|---|---|
| SEC-1 | HIGH | F1 (Landlock) | FIX_BEFORE_LIVE_AGENT_PROFILE | B, C, D |
| SEC-2 | HIGH | F1 (config permissions; EXP-2 for headless ask) | FIX_BEFORE_LIVE_AGENT_PROFILE | B, C, D |
| SEC-3 | HIGH→MED | F1 | FIX_IN_MVP | — |
| SEC-4 | HIGH (for D) | F2/F3 | FIX_BEFORE_NETWORK_ENABLED_PROFILE | D only |
| SEC-5 | MEDIUM | F1 | FIX_IN_MVP | — |
| SEC-6 | MEDIUM | F1 | FIX_IN_MVP | — |
| SEC-7 | MEDIUM | F1 | FIX_BEFORE_LIVE_AGENT_PROFILE | B, C, D |
| SEC-8 | LOW | F1 | FIX_IN_MVP | — |
| SEC-9 | LOW→MED | F1 | FIX_IN_MVP | — |
| ARC-1..6, 8, 9 | MED | F1 | FIX_IN_MVP | — |
| ARC-7 | MED | F1 | FIX_IN_MVP (+ gate for D) | D only |
| PROC-1 | Governance | n/a | DEFER_WITH_EXPLICIT_SCOPE_LIMIT | merge of PR #1 |
| Test evidence | MED | F1 | FIX_BEFORE_RELEASE | limited release |
| Packaging/CLI | MED | F1/F2 | FIX_BEFORE_RELEASE | limited release |

**No critical finding is placed in `ACCEPT_WITH_DOCUMENTED_RESIDUAL_RISK`.** The only
documented residuals are bounded and non-critical (kernel-level escape exposure, Landlock
TOCTOU semantics, `/proc` pending EXP-1) and are attached to specific profiles in `02`.
