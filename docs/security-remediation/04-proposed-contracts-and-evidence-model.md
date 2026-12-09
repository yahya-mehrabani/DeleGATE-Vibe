# 04 — Proposed Contracts and Evidence Model — DRAFT / NOT RATIFIED

> Proposed v2 contracts. They extend contracts-v1 (C-001..C-008) without breaking the
> v1 shapes where possible; changes that would break v1 are additive fields or new
> contract ids. All worker-produced data remains trust level `untrusted`.

## 1. Canonical identity model (fixes SEC-6 / ARC-6)

Five separate identities. Evidence binds to the **effective configuration identity**,
which is derived from — never declared by — the components that observe the dimensions.

| Identity | Fields (canonical JSON, sorted, compact) | Producer |
|---|---|---|
| `aid-…` Agent identity | `agent`, `agent_version`, `agent_binary_sha256`, `adapter_contract_version` | adapter + discovery probe |
| `pid-…` Platform identity | `os`, `os_release`, `kernel`, `machine`, `isolation_backend`, `backend_version`, `landlock_abi` | envelope/diagnostics at startup |
| `spid-…` Security-profile identity | `profile` (A/B/C/D), `net_mode`, `fs_ruleset_hash`, `env_allowlist_hash`, `landlock_tcp` (on/off/absent) | envelope |
| `cfg-…` Effective configuration | `agent_identity`, `model_requested`, `model_resolved` (or `"unknown"`), `effort` (or `"unknown"`), `invocation_mode`, `permission_policy_hash`, `security_profile_id`, `platform_id` | orchestrator/diagnostics **computed identically** by one shared function |
| `att-…` Attempt instance | `attempt id`, `isolation_id`, timestamps | orchestrator |

Rules:
- `sha256` digests are of the resolved CLI binary and of the canonical JSON of the FS
  ruleset / env allowlist — so *what is enforced* is part of identity, not just labels.
- Canonicalization: `json.dumps(fields, sort_keys=True, separators=(",",":"), ensure_ascii=True)`
  over a fixed field set; unknown-but-required fields are the literal string `"unknown"`,
  never omitted, never guessed (existing fingerprint discipline retained).
- Secret-shaped keys/values are rejected (existing rule retained).
- **No identity may be copied across profiles or platforms.** `cfg-` embeds `spid-` and
  `pid-`, so the old net-deny/net-allow fragmentation becomes *explicit and intentional*
  rather than accidental.
- Change semantics: any contributing change ⇒ new identity ⇒ all evidence for the old
  identity is `STALE` for the new one (it is not deleted; append-only registry).

## 2. Evidence lifecycle

```
DECLARED ──(probe observes)──▶ OBSERVED ──(adversarial canary/acceptance passes)──▶ VERIFIED
                                   │                                                  │
                                   ├──(contradicting probe)──▶ CONTRADICTED           │
                                   └──(not probed)───────────▶ UNKNOWN                │
VERIFIED/observed records ──(contributing dimension changes / TTL expiry)──▶ STALE
```

- Levels: `DECLARED`, `OBSERVED`, `VERIFIED`, `UNKNOWN`, `CONTRADICTED`, `STALE`
  (matches Charter §5 plus an explicit STALE state; STALE is a *verdict* computed from
  identity mismatch or TTL, not a stored level).
- **Producers:** only the component that observes the property may record it:
  - `security.isolation_verified` → **envelope** (per verified instance, identity = `spid`
    + `pid` + effective `cfg`); scope includes the canary results.
  - `operational.*` → diagnostics engine.
  - `quality.*` → validator/benchmark checker.
- **Freshness:** TTL default 24h (`max_age_s`), computed with UTC-correct parsing
  (SEC-8); a record is stale if expired OR if the requesting identity ≠ record identity.
- **Consumption:** policy (authorization precondition), selection (eligibility filter only).
  Selection reads evidence; it cannot write or upgrade it, and can never widen a permission.
- **Fail-closed consumption:** missing / expired / CONTRADICTED / UNKNOWN security evidence
  for the exact `cfg-` ⇒ no restricted-profile dispatch.

## 3. C-003 v2 — Policy decision (SEC-5, ARC-7)

```json
// request (orchestrator → policy)
{"kind": "dispatch",
 "attempt": "att-…",
 "effective_config": "cfg-…",
 "security_profile": "spid-…",
 "isolation": {"isolation_id": "iso-…", "state_source": "envelope_instance",
               "observed_state": "VERIFIED|FAILED|ABSENT",   // never caller-asserted
               "verification_ref": "record-id in registry"},
 "deadline_s": 600,
 "network": "none|allowlisted",
 "grants": ["plan:approved-hash"],        // from user authorization context only
 "budget": {"max_workers": 4, "active": 2}}
```

```json
// decision (append-only, persisted JSONL — fixes in-memory-only decisions)
{"request_digest": "sha256:…", "allow": false,
 "reason_code": "E_ISOLATION_UNVERIFIED|E_STALE_SECURITY_EVIDENCE|E_NO_FINGERPRINT|"
                "E_INVALID_DEADLINE|E_BUDGET_EXCEEDED|E_NETWORK_NOT_PERMITTED|"
                "E_GRANT_MISSING|E_IDENTITY_MISMATCH",
 "reasons": ["…"], "ts": "…Z"}
```

Construction rule (ARC-7): `PolicyService` instances are created **only** by the host
application entry point, with a grants context loaded from user-controlled configuration
(e.g. `delegate grant` writes `grants.json`). Library code (harnesses, benchmarks,
diagnostics) *receives* a policy instance and cannot construct an authorizing one.

New reason codes: `E_GRANT_MISSING` (consequential op without user grant),
`E_IDENTITY_MISMATCH` (request identity ≠ evidence identity).

## 4. C-005 v2 — Isolation verification (SEC-1/-9, Landlock)

```json
{"isolation_id": "iso-…", "backend": "namespace+landlock", "profile": "spid-…",
 "network": "deny|allow", "fs_ruleset_hash": "sha256:…",
 "canaries": {"net_ext_deny": "pass|fail", "net_dns_deny": "pass|fail",
              "net_ipv6_deny": "pass|fail", "net_allow_canary": "pass|n/a",
              "tmpfs_privacy": "pass|fail", "env_allowlist": "pass|fail",
              "fs_home_deny": "pass|fail", "fs_write_scope": "pass|fail",
              "fs_symlink_escape": "pass|fail", "fs_pinned_read": "pass|fail",
              "proc_scope": "pass|fail|residual", "tcp_lock": "pass|absent"},
 "state": "VERIFIED|FAILED", "error": null,
 "ts": "…Z"}
```

`VERIFIED` requires **all applicable** canaries `pass` in this instance. `net_allow_canary`
is `n/a` in deny profiles; `tcp_lock` is `absent` on ABI<4 platforms (recorded, and netns
then mandatory). The envelope itself appends the `security.isolation_verified` evidence
record on success.

## 5. C-002 v2 — events & outcome (ARC-9, SEC-3)

- Additive: global monotonic `seq` per attempt (per-stream counters retained as
  `stream_seq`); event records gain `attempt`, `cfg`, `profile` correlation fields.
- Raw capture: **off by default**; `capture_raw: true` requires plan-level grant, has a
  byte budget + TTL + user purge; redaction notes only structural classes (allowlisted env
  values are never present to leak). **No claim of generic secret detection.**

## 6. C-009 (new) — Grants and human approval

```json
{"grant": {"id": "gr-…", "subject": "network-egress|raw-capture|workspace-outside-write|"
           "git-commit|agent-install", "scope": {"profile": "C", "task": "…"},
           "authorized_by": "user", "created": "…Z", "expires": "…Z|null"}}
```

- Consequential operations check a **grant**, not a UI string. MVP: `git-push`,
  `publish`, `deploy` grants do not exist → operations are unavailable.
- `accept`/`reject` (existing C-001 human decision) remains the artifact-consumption gate;
  `decide()` records and the orchestrator enforces that downstream stages consume only
  `accepted` artifacts (ARC-8).

## 7. C-001 v1 (task/stage/attempt) — unchanged except

- `attempt.config_fingerprint` → `effective_config` (`cfg-…`), populated by the shared
  identity function; `E_IDENTITY_MISMATCH` replaces silent mismatch acceptance.

## 8. Compatibility / migration notes

- v1 field names kept where semantic; new fields additive ⇒ v1 consumers can ignore them.
- The three historical fingerprints (`cfg-178deaa2…`, `cfg-803d421d…`, `cfg-c117a6b3…`)
  remain valid identifiers of *old* evidence in the append-only registry but are never
  used for new dispatch authorization.
- Mock-worker profiles use the same identity model (`aid-` for the mock) so tests exercise
  the real path.
