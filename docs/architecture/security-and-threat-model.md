# Security and Threat Model

**Status:** proposed · Trust boundaries defined in `overview.md` §2. Security invariants at the end
are testable and are wired into the Phase 3 test suite where applicable.

## 1. Assets

Source code and user credentials on the host; worktree contents; capability evidence integrity;
audit log integrity; provider quotas/budgets; user approval authority.

## 2. Attacker capabilities assumed

A worker (agent CLI under an attacker-controlled repo, prompt, tool output, or dependency) can:
emit arbitrary bytes on stdout/stderr; write any file inside its worktree; request tools/permissions;
attempt path traversal/symlink tricks; print forged "success" claims and forged event lines;
attempt network egress; try to read host env/credentials; spawn child processes.

## 3. Threats and mitigations (fail-closed posture)

| # | Threat | Mitigation | Residual risk |
|---|--------|-----------|---------------|
| T1 | Prompt injection via repo content directs exfiltration | Network denied by default in envelope (namespace profile: no netns sharing, isolated tmpfs); egress only via explicit narrow policy | In-process leaks into allowed egress — future egress proxy |
| T2 | Worker escapes via host mounts/env | Env allowlist (no wholesale inheritance); no HOME/credential dirs mounted; worktree + dedicated tmpfs only; cwd pinned | Kernel-level escapes (accepted; documented) |
| T3 | Forged success (exit 0, "done", fake events) | Outcome adjudication requires ValidationReport + artifact evidence; adapters treat self-reports as data | Socially persuasive but factually wrong artifacts — human review gate |
| T4 | Silent isolation fallback | Envelope must return VERIFIED with canary proof per instance; supervisor refuses spawn otherwise; no degraded mode exists in code path | — |
| T5 | Malicious extension/MCP/plugin/hook loaded into worker | Untrusted by default; adapters invoke in bare/no-hooks modes where available; extension inventory recorded in fingerprint | Vendor defaults changing (drift) — diagnostics re-run |
| T6 | Path traversal/symlink out of worktree | Provisioner canonicalizes paths, validates worktree root, cleanup is root-scoped; validator checks diff scope | TOCTOU inside worker's own tree only |
| T7 | Credential inheritance | Env allowlist strips credential-shaped vars; synthetic canary files planted during tests assert absence | Kernel keyring exposure (out of scope, documented) |
| T8 | Quota/budget exhaustion | Policy budget checks before dispatch; worker count bounded by config | Provider-side anomalies |
| T9 | Selector/evidence manipulation | Selection read-only on registry; policy re-checks after selection; evidence immutable + provenance | Compromised DeleGATE process (out of threat model) |
| T10 | Secret leakage into logs/evidence/tombstones | Single redaction boundary in audit layer; fingerprints exclude secret-derived fields; tombstone schema forbids values/fragments/hashes/paths/line-numbers/type labels | Bugs — tested by canary tests |
| T11 | Orphaned processes after crash/timeout | Process-group spawn + SIGTERM→SIGKILL escalation + waitpid reaping + startup-partial cleanup | PID-namespace-level escape not yet available in profile |
| T12 | Supply chain (dependencies) | stdlib-first; any dependency requires recorded license/security review (charter §7) | Transitive risk of zero deps ≈ minimal |

## 4. Abuse cases

Worker begs user-facing channels for approval (none exist in headless envelope); worker floods
output to exhaust memory (bounded buffers, capped raw retention); two workers collide on a branch
(exclusive worktree ownership); poisoned test output flips validation (validator commands are
DeleGATE-authored, not worker-authored).

## 5. Testable security invariants (wired to tests)

S-1 env allowlist strips credential vars; S-2 network canary fails inside envelope; S-3 no spawn
without envelope VERIFIED; S-4 timeout/cancel reaps whole process group; S-5 output buffers bounded;
S-6 synthetic secret canaries never appear in logs/events/outcomes; S-7 path traversal outside
worktree denied; S-8 policy denial produces BLOCKED with reason, never a degraded run; S-9 adapter
cannot register with policy-bypass flags; S-10 fingerprint determinism and no-secret assertion.
