# DeleGATE Contracts — v1 (language-neutral)

**Version:** 1.0.0 · **Status:** proposed · All examples synthetic. All worker-produced data is
trust level `untrusted`. Adding optional fields is backward-compatible; changing/removing required
fields requires a major version.

## C-001 Task / Stage / Attempt (JSON)

```json
{
  "task": {"id": "task_01", "objective": "string", "constraints": ["string"],
           "repo_root": "/abs/path", "deliverables": ["string"],
           "deadline_s": 1800, "budget": {"max_workers": 2}},
  "stage": {"id": "stage_01", "task": "task_01", "depends_on": [], "template": "string"},
  "attempt": {"id": "attempt_01", "stage": "stage_01", "idempotency_key": "attempt_01",
              "config_fingerprint": "cfg-...", "created_at": "2026-12-08T00:00:00Z"}
}
```
Required as shown; `budget.max_workers` ≥ 1; DAG acyclic. Errors: cycle → `E_DAG_CYCLE`; duplicate
idempotency key on non-terminal attempt → `E_DUPLICATE_DISPATCH`.

## C-002 Worker spawn request, normalized events, terminal outcome

Spawn (DeleGATE→supervisor, trusted):
```json
{"attempt": "attempt_01", "argv": ["/abs/worker", "--flag"], "cwd": "/abs/worktree",
 "env": {"ALLOWED": "kv"}, "isolation_id": "iso_01", "deadline_s": 600, "stdout_bound": 1048576}
```
Normalized event (worker→core, **untrusted**, adapter-normalized):
```json
{"v": 1, "attempt": "attempt_01", "seq": 3, "stream": "stdout|stderr|event",
 "type": "text|model_identity|tool_request|status|parse_error",
 "data": {}, "ts": "2026-12-08T00:00:00Z"}
```
Terminal outcome (core-adjudicated, trusted):
```json
{"v": 1, "attempt": "attempt_01",
 "outcome": "succeeded|failed|blocked|partial|cancelled|timed_out|unknown",
 "reason_code": "E_...", "evidence": ["validation_report", "reap_proof"],
 "exit_code": 0, "self_report": {"received": true, "trusted": false}}
```
Prohibited: secret values or secret-derived metadata anywhere. `exit_code` is recorded data, never
adjudication. `unknown` is valid and final. Malformed event lines become `parse_error` events; they
never abort the stream.

## C-003 Policy request / decision

```json
{"request": {"kind": "dispatch|privileged_action", "attempt": "attempt_01",
             "config_fingerprint": "cfg-...", "isolation_required": true,
             "deadline_s": 600, "scope": ["worktree.write", "no.network"]}}
{"decision": {"allow": false, "reason_code": "E_ISOLATION_UNVERIFIED",
              "reasons": ["isolation instance not verified"], "request_digest": "sha256:..."}}
```
Decisions are append-only and deterministic for identical requests. Denial never degrades to a
weaker run.

## C-004 Workspace provision / release

```json
{"provision": {"attempt": "attempt_01", "repo_root": "/abs/repo",
               "base_ref": "main", "branch_prefix": "delegate/attempt_01"}}
{"workspace": {"worktree": "/abs/state/worktrees/attempt_01", "branch": "delegate/attempt_01",
               "artifact_dir": "/abs/state/artifacts/attempt_01", "owner": "attempt_01"}}
```
Cleanup is idempotent and root-scoped; releasing an already-released workspace succeeds.

## C-005 Isolation profile / verification

```json
{"profile": {"backend": "namespace", "v": 1,
             "mounts": {"worktree": "rw", "tmpfs": ["rw:/tmp"]},
             "network": "deny|allow", "env": "allowlist", "privilege": "unprivileged"}}
{"verification": {"isolation_id": "iso_01", "state": "VERIFIED|FAILED",
                  "canaries": {"net": "pass", "fs_escape": "pass", "env": "pass"},
                  "timestamp": "2026-12-08T00:00:00Z"}}
```
`VERIFIED` requires all canaries `pass` **in this instance**; anything else is FAILED and blocks
dispatch (C-003). Container backend is declared but returns FAILED on this host (daemon absent).

v1.1 (2026-12-08): `network` takes `deny` (default; egress must FAIL, canary to 127.0.0.1:1) or
`allow` (egress must SUCCEED, canary to 1.1.1.1:443; only for live agents, only when
`PolicyService.network_permitted` is explicitly true — ADR-0004). The profile additionally FAILS
verification when `state_dir` is under `/tmp`, which the namespace profile overmounts with a
private tmpfs: persistent worker state would be silently ephemeral (S-2).

## C-006..C-008 (schema placeholders for Phases 4–6)

C-006 EvidenceRecord, C-007 Selection, C-008 ValidationReport follow the same versioning rules;
fields defined in the Phase 4/5/6 implementation reports before use.
