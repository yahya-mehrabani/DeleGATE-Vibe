# 02 — Execution Profiles and Threat Boundaries — DRAFT / NOT RATIFIED

> Capability-scoped product definition. The purpose of this matrix is to make it
> **impossible to mislabel a weaker mode as a stronger one**, and to let the project keep
> delivering while stronger modes are disabled.

## 1. Assets and actors

**Assets:** host user data (home, SSH/agent credential stores, browser profiles); source
code and worktrees; capability evidence integrity; audit/event records; provider quotas;
the user's approval authority; provider accounts (none present today — Q-2 open).

**Actors:**
- *Owner/user* — human. Only source of authorization and approvals.
- *DeleGATE core* (orchestrator, policy, evidence, audit) — trusted. Runs with the user's
  privileges; the threat model does not cover a compromised core (documented assumption,
  unchanged from the PR threat model T9).
- *Worker/agent CLI* — **untrusted**. Can be prompt-injected by repository content, tool
  output, model output, or dependencies.
- *Adapter* — protocol knowledge only; untrusted for enforcement purposes.

**Threat assumptions (worker-capable of):** arbitrary stdout/stderr bytes; writes inside
anything it can reach; path/symlink tricks; forged success claims and events; attempts at
network egress; reading host env/files; spawning children. (Consistent with the PR threat
model §2; unchanged.)

## 2. Trust boundaries

```mermaid
flowchart LR
  subgraph HOST["Host (user uid)"]
    USER[User / owner]
    CORE["DeleGATE core (trusted): policy · evidence · orchestrator · audit"]
    subgraph ENV["Isolation envelope instance (per attempt)"]
      JAIL["jail-init: apply Landlock ruleset → set env → exec"]
      WORKER["Worker process tree (untrusted)"]
    end
  end
  USER -->|plan + grants + approvals| CORE
  CORE -->|spawn request (argv, cwd, isolation_id)| ENV
  JAIL --> WORKER
  WORKER -.->|"events (untrusted data)"| CORE
  CORE -.->|"adjudicated outcomes"| USER
```

Boundary 1: **host ↔ envelope** — kernel namespaces (user/mount/pid/ipc/net) + Landlock.
Boundary 2: **envelope ↔ worker** — env allowlist, cwd pinning, event stream as untrusted
data only. Boundary 3: **worker ↔ world** — network namespace + Landlock TCP; agent-side
permission config (supplementary only). Boundary 4: **core ↔ user** — grants and approval
records; the core never self-authorizes.

## 3. Profile matrix

### Profile A — Mock / Development
- **User/use case:** developers building and testing DeleGATE itself.
- **Workers:** deterministic mock/test workers only. No real agent CLI, no credentials,
  no external side effects by construction.
- **Backend:** the same envelope when the host supports it (keeps test fidelity);
  on hosts without userns the supervisor may run mock workers directly **flagged**
  `isolation=none` in every record.
- **Guarantees:** none about containment — **must never be cited as proof of real-agent
  containment.** Its guarantees are determinism, adjudication truthfulness, evidence/policy
  plumbing correctness.
- **Platform:** any OS with Python 3.12.
- **Non-goals:** no real agents, no secrets, no network.
- **Availability:** MVP (available now).

### Profile B — Attended Local
- **User/use case:** the user is present and watches each dispatch; interactive debugging
  of one delegated task with a real agent.
- **Workers:** real agent CLI (OpenCode v2.x first), one adapter with a verified support
  contract (see `03` §8).
- **Boundary (enforced):** unprivileged userns (user/mount/pid/ipc/net-deny) + Landlock FS
  allowlist + Landlock TCP deny-all + env allowlist (no credentials) + agent-side
  deny-by-default permission config + canaries verified per instance.
- **What is NOT protected (mandatory user-visible label):** this is *attended convenience
  isolation*, **not** a security boundary against a determined adversary and **not** T0/T1
  unattended security. Kernel-level escapes, EXP-1 residuals, and agent-side
  permission-bypasses are in scope as risks.
- **Tool/human behavior:** agent tool activity is deny-by-default with an explicit allowlist
  chosen by the plan; every dispatch is user-initiated; results require explicit
  accept/reject before any downstream stage consumes artifacts.
- **Non-goals:** no unattended operation, no network egress, no credentials, no writes
  outside the attempt workspace + provisioned state.
- **Preconditions/fail-closed:** Landlock available (ABI ≥1, TCP ≥4 preferred) and all
  canaries pass; else dispatch refused. Fails closed on any canary failure.
- **Availability:** after Stage-2/3 gates (R-8..R-11, R-13).

### Profile C — Enforced Local Unattended
- **User/use case:** plan approved once; multiple stages/parallel workers run without a
  human per dispatch (the Charter's T0/T1 class).
- **Boundary:** Profile B boundary **plus**: evidence chain consumed by policy (SEC-5/6
  fixed), verified per (effective config × security-profile × platform) identity, and the
  full adversarial acceptance suite from `05` passing on the target platform.
- **Tool/human behavior:** no interactive approvals mid-plan; the approved plan + grant
  set is the authorization; anything outside it is denied or unavailable.
- **Non-goals:** no network egress; no consequential external operations (impossible by
  capability withholding).
- **Preconditions:** everything in B, plus R-5/R-6 (evidence loop), R-12 (per-profile
  acceptance runs), CI execution evidence.
- **Fail-closed:** missing/stale/contradicted evidence for the exact identity → dispatch
  refused (`E_STALE_SECURITY_EVIDENCE`); host without Landlock/unshare → profile
  unavailable on that host (reported, never degraded).
- **Availability:** after Stage-2/5 gates. **Currently disabled.**

### Profile D — Network-enabled Unattended
- **User/use case:** live providers that require egress, unattended.
- **Boundary:** Profile C **plus** destination-scoped egress: HTTP(S) CONNECT proxy
  running in the policy namespace; netns routes all egress to the proxy only; private /
  link-local (incl. `169.254.169.254`) / loopback / RFC1918 / ULA ranges blocked at the
  proxy and in the netns; DNS resolved by the proxy (no direct DNS); IPv4+IPv6; deny-by-
  default per-domain allowlist authored by the user. Proxy-bypass attempts are canary-tested.
- **Status:** **DEFERRED.** Enforcement is F2/F3 (proxy component + netns plumbing + DNS
  design). The `net-allow` profile shipped in PR #1 is retired as a product capability.
- **Re-enable evidence:** full network test matrix (`05` §4) passing, including direct-IP,
  IPv6, DNS-rebinding, proxy-bypass, and metadata-endpoint negative tests.
- **Availability:** not offered in MVP, internal testing, or first release.

**Anti-mislabeling rule:** every persisted dispatch record and user-facing message carries
`profile: A|B|C|D` and, for B, the literal string "attended convenience isolation — not a
security sandbox". A record produced under A may never be counted as live-agent evidence.

## 4. Allowed/denied capabilities per profile

| Capability | A | B | C | D |
|---|---|---|---|---|
| Read host `$HOME`, SSH/config/agent stores | denied | **denied (Landlock)** | denied | denied |
| Write outside attempt workspace / provisioned state | denied | denied | denied | denied |
| Read host `/etc` (except pinned certs/resolver) | denied | read-only pinlist | read-only pinlist | read-only pinlist |
| Execute agent CLI + system toolchain | n/a | yes (ro) | yes (ro) | yes (ro) |
| Environment credentials | none | none | none | none |
| Network egress | none | **denied (netns + Landlock TCP)** | denied | proxy-allowlisted only |
| Git commit in attempt workspace | allowed (worktree) | allowed | allowed | allowed |
| Git push / publish / deploy | **unavailable** (no creds/no net) | unavailable | unavailable | unavailable (grant-brokered; not in MVP) |
| Host process enumeration (`/proc` others) | n/a | EXP-1 / residual | EXP-1 / residual | same as C |
| New attempt without evidence | n/a | refused | refused | refused |

## 5. Platform and adapter support matrix

| Platform | Profile A | B | C | Notes |
|---|---|---|---|---|
| Linux kernel ≥6.7, unprivileged userns, Landlock ABI ≥4 | yes | **supported** | supported (post-gates) | development host verified: Debian 13 / 6.18.62 / ABI 7 |
| Linux kernel 5.13–6.6 (Landlock fs, no TCP ABI) | yes | conditional: netns mandatory + Landlock fs; TCP layer absent → still supported **only** because netns is enforced and canaried | same | degrade honestly; record `landlock_tcp=absent` |
| Linux without userns or Landlock | yes (flagged `isolation=none`) | **unavailable (fail-closed)** | unavailable | user-visible: "secure profiles unsupported on this host" |
| WSL2 (kernel ≥5.15 custom) | expected yes | **FU — needs acceptance run** (EXP-3) | FU | no config changes made; verdict after test matrix |
| macOS / Windows-native | yes (A only) | unavailable | unavailable | per existing D-010 |

| Adapter | A | B | C | Support contract status |
|---|---|---|---|---|
| Mock worker | yes | n/a | n/a | deterministic; in-tree |
| OpenCode v2.4.6 | — | after R-11/R-13 | after C gates | permissions config (F1) + headless `ask` semantics probe (EXP-2) pending |
| Claude Code / Codex CLI / Antigravity CLI | — | unsupported until contract defined | — | documentary research only (PR Track A) |

## 6. User-visible limitation language (mandatory strings)

- Profile A: "Deterministic mock workers. No real-agent containment is claimed or tested."
- Profile B: "Attended convenience isolation: the agent runs confined to its workspace
  without network or credentials, but this is not a security sandbox and requires a
  human to be present."
- Profile B/C on limited hosts: "Secure profiles are unavailable on this host (missing
  kernel feature: <feature>). No degraded mode is offered."
- Profile D (until enabled): "Network-enabled unattended execution is not implemented.
  Network is denied in all current profiles."

## 7. Fail-closed summary

Any of: canary failure, missing Landlock, state_dir under `/tmp`, missing/stale/
contradicted security evidence for the exact identity, absent isolation instance,
invalid caller-asserted state → dispatch refused with a precise reason code. There is no
degraded mode and no fallback that silently weakens a boundary (PR's existing ADR-0003
discipline is retained and extended to the Landlock layer).
