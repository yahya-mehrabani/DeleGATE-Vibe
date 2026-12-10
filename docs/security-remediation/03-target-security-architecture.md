# 03 — Target Security Architecture — DRAFT / NOT RATIFIED

> Design-only. Component responsibilities, enforcement points, data/control flow, and the
> backend option comparison. Modular monolith (existing ADR-0002) is preserved; no new
> abstraction without a concrete consumer.

## 1. Component responsibilities

| # | Component | Inputs | Outputs | Authority it HOLDS | Authority it does NOT hold | Trust | Failure behavior | Key security responsibilities | Contract | Testing |
|---|---|---|---|---|---|---|---|---|---|---|
| 1 | **Agent Adapter** | task/prompt, session id, permission policy *reference* | argv, env *requests*, event mapping | builds invocation; declares capabilities | **no** permission grants, no env authority, no isolation control | untrusted for enforcement | malformed mapping → `parse_error`, never abort | invoke agent with deny-by-default permission config; never pass credentials | C-002 producer side | unit + per-adapter permission probes |
| 2 | **Runtime/Process Supervisor** | verified isolation instance, spawn request | terminal outcome + evidence, bounded events | process lifecycle only | no policy decisions, no capability grants | trusted | timeout/cancel → terminate tree, reap, truthful outcome | process-group kill, PID-namespace reaping, output bounds, global seq | C-002 consumer | unit/integration incl. adversarial modes |
| 3 | **Workspace Provisioner** | repo root, attempt id, base ref | worktree + branch + artifact dir; release | workspace ownership, path policy | no execution | trusted | refuses paths outside root; idempotent release | per-attempt isolation of writes; cleanup | C-004 | unit + orchestrator integration |
| 4 | **Isolation Backend / Envelope** | profile spec, state_dir, worktree | verified instance (+ evidence record it emits) | creation & verification of boundaries; **emits `security.isolation_verified`** | no task decisions | trusted; fails closed | any canary failure / unsupported feature → FAILED, dispatch refused | FS allowlist (Landlock), netns, env allowlist, canaries | C-005 v2 (see `04`) | kernel integration + adversarial canaries |
| 5 | **Policy Service** | dispatch request **with observed verification reference**, grants context | deterministic allow/deny + persisted decision | allow/deny of dispatch & privileged actions | cannot be constructed to self-authorize (grants come from user context) | trusted | deny → precise reason code; never degrades | checks observed state, identity match, budget, network grant | C-003 v2 | unit + property tests (determinism) |
| 6 | **Capability/Evidence Registry** | records from observing components (envelope, diagnostics, validators) | latest-by-identity; staleness verdicts | records & reads evidence | never grants permissions; never fabricates | trusted | append-only; parse errors quarantined | identity binding, freshness, separation of security vs quality evidence | C-006 | unit + staleness tests |
| 7 | **Diagnostics** | adapter, profile, state dir | evidence records (levels: Declared/Observed/Verified/...) | runs bounded probes; records what it observes | must not broaden a probe result into a general guarantee | trusted | probe failure → recorded failure, never skipped silently | per-probe supervisor/envelope instances; scope-limited claims | C-006 producer | unit + live-agent (skippable, recorded) |
| 8 | **Orchestrator** | user-authored plan, adapters, policy, envelope, registry | per-stage truthful outcomes; plan state | scheduling & selection *recommendation* | cannot grant permissions; cannot bypass policy | trusted | stage failure → truthful stage outcome; plan continues; no whole-plan crash | selection consumes evidence; releases resources on all paths; workspace via provisioner | C-001/C-007 | unit/integration incl. failure injection |
| 9 | **Human Approval Boundary** | user grants (CLI/config), plan approval, accept/reject | grant records; decision records | defines what the policy may permit | nothing — it cannot *execute* anything | trusted (user) | ambiguous request → deny | consequential ops require grants; capability withholding is the enforcement | C-009 | unit + workflow tests |
| 10 | **Audit/Artifact Layer** | events, decisions, outcomes, evidence refs | JSONL audit log, bounded event stream, optional opt-in raw capture | single redaction/write boundary | no secret storage; no raw env values | trusted | corrupt record quarantined; single writer | retention default-off for raw; correlation ids; no secrets by construction | C-002/C-010 | unit + redaction/retention tests |

## 2. Data / control flow per dispatch

```mermaid
sequenceDiagram
  participant U as User
  participant O as Orchestrator
  participant S as Selection (rule-based)
  participant R as Evidence Registry
  participant P as Policy Service
  participant E as Envelope (ns + Landlock)
  participant W as Supervisor
  participant A as Adapter
  U->>O: approved plan (stages, grants)
  O->>S: candidates for stage
  S->>R: eligibility by evidence (read-only)
  S-->>O: candidate + selection reason
  O->>E: create instance (profile, worktree, state)
  E->>E: canaries (net, tmpfs, env, Landlock FS/TCP)
  E->>R: emit security.isolation_verified (identity-bound)
  O->>P: dispatch request + OBSERVED verification ref + identity
  P-->>O: allow (or deny: reason)
  O->>A: build spawn (deny-by-default permission config)
  O->>W: run inside VERIFIED instance
  W-->>O: adjudicated outcome + evidence
  O->>U: stage result; accept/reject recorded
```

Ordering is normative: **verification precedes the policy decision** (SEC-5 fix); the
policy request carries the instance id of a `Verification` the envelope actually produced.

## 3. Enforcement points (preventive, in enforcement order)

1. **Capability withholding (strongest):** no credentials in env; no home/config mounts;
   no network in A/B/C; git-push/publish impossible.
2. **Kernel namespaces:** pid/ipc/user/mount isolation; net namespace for egress deny.
3. **Landlock FS allowlist:** workspace + provisioned state rw; system toolchain rx;
   pinned read paths; everything else denied — applied before exec, inherited by the
   whole worker tree.
4. **Landlock TCP deny:** in net-deny profiles, TCP connect/bind denied even if the netns
   were misconfigured (defense in depth; ABI ≥4 hosts).
5. **Agent-side permission config:** deny-by-default tool rules injected via
   `OPENCODE_PERMISSION` (supplementary; never primary).
6. **Deterministic policy gate:** identity, observed verification, budget, grants.
7. **Human approval:** plan approval + explicit accept/reject; recorded.

Monitoring (events, audit) is supplemental and never substitutes for 1–6.

## 4. Filesystem isolation design (SEC-1)

**Mechanism:** `landlock_create_ruleset` + path-beneath rules, applied by `jail-init`
(stdlib `ctypes`, ~150 lines) inside the namespace, immediately before `exec` of the
worker wrapper. Handled rights: `EXECUTE`, `WRITE_FILE`, `READ_FILE`, `READ_DIR`,
`REMOVE_*`, `MAKE_*`, `REFER` (per supported ABI). Unknown ABI features are disabled and
recorded, never guessed.

**Allowlist (Profile B/C default):**
- `rw`: attempt workspace (worktree or workspace dir), attempt home/state dir, envelope
  tmpfs `/tmp`.
- `rx`: `/usr`, `/bin`, `/sbin`, `/lib`, `/lib64`, interpreter site-packages, agent-CLI
  install prefix (e.g. `~/.local/bin/opencode` binary + its lib tree, read-only — path
  allowlisted explicitly, never the whole home).
- `r`: `/etc/ssl`, `/etc/resolv.conf`, `/etc/hosts`, `/etc/nsswitch.conf`,
  `/etc/alternatives`, `/etc/passwd` (id resolution only), CA store paths.
- `rw` device bits: `/dev/null`, `/dev/urandom`, `/dev/random`; `/dev/pts` as needed.
- Everything else — including `$HOME` at large, `/root`, `/var`, `/run`, host sockets,
  other workspaces — **denied by absence of a rule**.

**Explicitly handled hazards:** symlinks (Landlock evaluates resolved paths at access
time; canaries attempt symlink escapes); mount propagation (namespace private;
`unshare --mount` semantics; canary asserts host `/tmp` and a host sentinel are
invisible); `/proc` and `/sys` (EXP-1: try fresh `mount -t proc` inside the userns; if
the host forbids it, Landlock denies all of `/proc` except `/proc/self` subtree and all
of `/sys`, and the residual "enumerate host processes" is recorded per platform);
`/run` host sockets (denied by absence; canary attempts connect to
`/var/run/docker.sock` and must fail).

**Verification boundary:** the ruleset is canary-verified **per instance**: read canary
in `$HOME` must fail; write outside workspace must fail; read of workspace + pinned
system paths must succeed; symlink-escape must fail. No verified instance without these
canaries. Landlock availability is probed at startup; absence → Profiles B/C unavailable
(fail-closed, per `02` §5).

## 5. Process, tool execution, and credentials

- **Process containment:** pid namespace + `start_new_session` + process-group
  SIGTERM→SIGKILL→reap (existing, retained). Children die with the namespace init.
- **Tool execution layering:** agent-side permission config (deny-by-default; supplementary)
  ⊂ Landlock FS (what tools can touch) ⊂ netns/Landlock TCP (where they can talk) ⊂ policy
  (whether the dispatch exists at all). A tool-call event is data, never authorization.
- **Consequential operations:** git push / publish / deploy are **technically unavailable**
  in MVP profiles (no credentials, no egress). A future grant-brokered path (C-009) would
  proxy credentials per operation via short-lived tokens; not designed in detail until a
  concrete need is ratified.
- **Credentials:** workers receive none. Agent CLIs used in supported profiles must operate
  without host credentials (OpenCode free models today) or via an explicit, separately
  designed broker (FU, deferred; gated on Q-2). No home/config directory is ever mounted.

## 6. Backend option comparison (required)

| Option | Enforceability | WSL2/dev-host compat | Privileges/installs | Ops burden | Perf | Portability | Failure modes | Testability | Class |
|---|---|---|---|---|---|---|---|---|---|
| **1. unshare userns + Landlock (recommended)** | FS+net+proc enforced, canary-verifiable | works now (probed: userns OK, Landlock ABI 7) | none (kernel features, no installs) | low (in-tree stdlib code) | negligible | Linux 5.13+; WSL2 likely (EXP-3) | fail-closed on unsupported host | excellent (in-process canaries + CI) | **F1** |
| 2. bwrap | strong FS bind allowlist | absent; needs install | `bubblewrap` pkg (setuid or userns) | medium (external dep, version drift) | low | good | fails closed if absent | good | F2 |
| 3. Rootless Podman | strongest (image, cgroups, pasta net) | absent; needs install + userns config | podman install, ~100s MB | medium-high (image mgmt, storage) | medium (image pull/start) | good | daemon-less but heavier; new failure surface | good but slower | F3 |
| 4. VM / remote runner | strongest | heavy | hypervisor or cloud | high | high | poor (per-platform) | blast-radius small, ops heavy | medium | F3/F4 for MVP |
| 5. Existing PR envelope only (no FS layer) | **net+proc only; FS open** | works | none | low | negligible | same as 1 | **fails Charter §4.1 for real agents** | good for what it tests | F1 but **insufficient** |

**Recommendation:** Option 1. It is the only choice that is enforceable, zero-dependency,
immediately testable in the actual environment, and honest about its residuals. Options 2/3
are fallbacks if a platform blocks Landlock; Option 4 is out of scope until a concrete
operational requirement exists. Network narrowing (Profile D) would later add a user-space
CONNECT proxy inside the netns (F2) — designed, deferred.

## 7. Network architecture

- **A/B/C:** netns deny (`--net`) + Landlock TCP deny + external/IPv6/DNS must-fail
  canaries. No partial modes.
- **D (deferred sketch):** egress only via CONNECT proxy bound inside the namespace;
  nftables-in-netns (possible with mapped root; EXP-4) as second layer; proxy does DNS;
  per-domain allowlist from user grants; metadata/link-local/loopback/RFC1918 denied in
  proxy and namespace; IPv6 dual handling; proxy-bypass canaries. All F2/F3 — deferred.

## 8. Adapter support contract (Stage 3)

For an adapter to be eligible for B/C at version V, the adapter must:
1. Accept a deny-by-default permission policy object (OpenCode: `OPENCODE_PERMISSION`
   JSON — current docs confirm env-injection merged last).
2. Headless semantics known: what `ask` resolves to when no interactive client exists
   (EXP-2). If `ask` cannot be safely resolved headless, contract requires `deny`.
3. Emit mapped events with a stable envelope (existing `map_opencode_line`).
4. Pass artifact-checked probes: echo, structured output, session resume, edit behavior,
   **denied-tool attempt**, **external-directory attempt**.
5. Record per-version evidence under the canonical identity (`04`); version change ⇒
   re-verification.

An adapter that cannot meet 1–4 at a given version is **unsupported in B/C** at that
version; the rest of DeleGATE continues on other adapters/mock.

## 9. Fail-closed behavior summary

Every layer's failure produces a refused dispatch or a truthful failed outcome: unsupported
kernel feature → profile unavailable; canary failure → FAILED instance, no spawn; policy
deny → `blocked` stage with reason; worker crash → `failed`; supervisor internal error →
stage `unknown`/`failed` and plan continues (ARC-2 fix); cleanup failure → recorded, never
silent.
