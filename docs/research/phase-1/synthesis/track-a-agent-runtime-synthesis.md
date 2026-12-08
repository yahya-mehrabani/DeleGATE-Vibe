# Track A Synthesis — Agent and Runtime Ecosystem

**Date of research:** 2026-12-08 · **Scope note:** the expected 33-report external corpus does not
exist in this repository (see `docs/execution/phase-0-baseline.md`). This synthesis is fresh
primary-source desk research at reduced scope. All agent claims below are **documentary** evidence
unless marked Observed (none are operational — no agent CLIs were installed in this environment).

## 1. Executive summary

All five investigated coding-agent CLIs expose a non-interactive invocation path, but they differ
materially in output contracts, permission semantics, sandbox ownership, and exit-code honesty.
The single most consequential Track A finding for DeleGATE: **at least two of the five candidates
have documented behaviors where a run completes successfully (exit 0) without doing the requested
work** — Claude Code may exit 0 before a backgrounded sub-command finishes (pre-v2.1.295 behavior),
and both `agy -p` (issue #76, empty-output bug) and Copilot CLI (denied tool requests) can finish
"successfully" having declined the actual edits. This independently confirms the charter rule that
exit codes are not proof of success. Second finding: agent-provided sandboxes (Codex, Antigravity)
are real but *agent-owned*; DeleGATE cannot verify their activation from outside, so they cannot
satisfy DeleGATE's verified-isolation requirement alone.

## 2. Input inventory

No local corpus. Sources: official docs (code.claude.com, developers.openai.com, antigravity.google,
docs.github.com, opencode.ai/herdr.dev), canonical GitHub repositories, and a small number of
corroborating engineering write-ups. Shared-source audit: several blog posts (agentscamp, fenbs,
freakyjolly, continuumcode) cite the same Anthropic headless docs; they were treated as one source.
Community pages (clis.dev, devhints, cheatsheets) corroborate but are anecdotal-grade.

## 3. Candidate comparison

| Dimension | Claude Code | Codex CLI | Antigravity CLI (`agy`) | OpenCode | Copilot CLI |
|---|---|---|---|---|---|
| Canonical source | Anthropic official docs; distribution via npm/native | `github.com/openai/codex` (Rust, Apache-2.0) [Declared; license per repo page + secondary sources] | `github.com/google-antigravity/antigravity-cli` (repo exists; **no license file — proprietary binary**) [Declared] | `github.com/opencode-ai/opencode` (opencode.ai). `github.com/sst/opencode` also exists — **upstream relationship unverified**; treat as fork/transfer-detection case | `github.com/github/copilot-cli` |
| Headless entry | `claude -p` | `codex exec` | `agy -p` | `opencode run` (also `opencode -p` alias per Go pkg docs) | `copilot -p` |
| Structured output | `--output-format json/stream-json`, `--json-schema`, stdin stream-json | progress→stderr, final message→stdout; JSONL session rollout | `--output-format json/stream-json`, `--json-schema` | `--format json` (ndjson event stream) | `--output-format json` |
| Session resume | `--resume <id>`, `--fork-session`, `--continue` | session rollout files, `--ephemeral` to skip | `--continue` (per secondary source; needs verification) | `-c`, `-s <id>`, `--fork`, `serve` + `--attach` | `--resume`, `--continue`, session restore |
| Permission model | `--allowedTools`, `--permission-mode`; interactive approval otherwise | sandbox mode × approval policy (separate settings) | execution modes: default(auto-Ask)/auto/strict; `toolPermission` settings; headless has no one to ask | config `permission {edit,bash}`; **non-interactive auto-approves permissions** per Go pkg docs [Declared — needs operational check] | `--allow-tool` rules; non-interactive **denies** uncovered tool requests [Corroborated] |
| Agent-owned sandbox | not OS-level by default; `--bare` skips local hooks/plugins/MCP | OS-enforced (Landlock/seccomp-class on Linux) [Declared]; `danger-full-access` documented | terminal sandbox: nsjail (Linux)/sandbox-exec (macOS)/AppContainer (Windows) [Declared]; `enableTerminalSandbox` setting | none documented | `copilot sandbox` subcommand [Declared] |
| Exit-code honesty | exit 0 possible before background work finishes (pre-2.1.295); auth errors printed on stdout [Declared, official docs] | read-only default for `exec` reduces silent-mutation risk | **known bug: headless approval refusal → silent decline, exit 0** [Declared, upstream issue #76 via agy-headless-bridge] | unverified | task can finish without work when tool requests denied [Corroborated] |
| Auth class | subscription OAuth (`setup-token`) or API key; per-doc token tied to individual's subscription | ChatGPT auth or API key; docs explicitly warn against job-level `OPENAI_API_KEY` in repo-code workflows | cached credentials; GEMINI_API_KEY alternative; **ToS clause 6 explicitly permits headless use incl. as tool/subagent from another harness** [Declared, ToS read 2026-12-01 per secondary] | per-provider credentials (`auth.json`) | `COPILOT_GITHUB_TOKEN`/`GH_TOKEN`/`GITHUB_TOKEN` env precedence |
| Cost controls | `--max-budget-usd` | approval policy + plan; usage-based | AI credit pools / tiers | provider-dependent | GitHub billing |

## 4. Five-lens analysis

- **Architecture-first:** every candidate separates "final message" from "progress stream" differently (stdout/stderr split for Codex & agy; envelope events for Claude/OpenCode). A DeleGATE adapter contract must normalize this per-adapter, never in core.
- **Implementation-first:** all five are subprocess-drivable with argument arrays; no PTY required for headless paths (PTY needed only for interactive/TUI surfaces — Herdr's domain). Session resume is universally present but schema-divergent.
- **Security-first:** agent sandboxes are agent-trusted code evaluating policy; DeleGATE cannot observe their enforcement. Copilot and OpenCode headless modes make permission failures *silent by design* (deny-and-continue or auto-approve). `--bare`-style flags (Claude) and herdr-core's secrets-in-scrollback warning confirm that extension/hook surface and terminal buffers are leak vectors.
- **Evaluation-first:** none of the CLIs report a machine-verifiable task-completion signal beyond their own claims; stdout/stderr/JSON envelopes are necessary but insufficient ground truth. Benchmarks must use external checks.
- **Critical/systems-first:** Herdr (TUI / herdr-core / App are three distinct surfaces; core is Apache-2.0 Rust/Zig with OSC 7501 status protocol and agent-spawns-agent semantics) is a supervision/convenience layer — screen/OSC-derived status is detection, not enforcement; herdr docs themselves treat terminal reads as human evidence. It cannot serve as DeleGATE's isolation layer. Its child-agent model (children die with parent unless `--outlive-parent`) is a useful process-tree reference model.

## 5. Verified facts vs claims (evidence labels)

- Verified (documentary): existence and current major invocation surfaces of all five CLIs as of 2026-12; Claude Code headless flags incl. `--output-format`, `--json-schema`, `--resume`, `--max-budget-usd`, `--bare` (code.claude.com/docs/en/headless); Codex `exec` default read-only sandbox and stderr/stdout split (developers.openai.com/codex/noninteractive); agy headless stdout/stderr split and no silent model fallback (antigravity.google/docs/cli/headless); Copilot CLI env-var auth precedence (docs.github.com).
- Corroborated: Copilot denied-tool-request behavior (GitHub docs warning + clis.dev operational note); OpenCode auto-approval in non-interactive mode (two doc surfaces).
- Declared (unverified here): Codex OS-sandbox internals; agy sandbox backends per-OS; Antigravity ToS clause text (secondary quotes, ToS read 2026-12-01); OpenCode `-p` alias semantics.
- Contradicted/inconsistent: OpenCode canonical upstream (sst/opencode vs opencode-ai/opencode) — flagged, not resolved.
- Unknown: quota-pool concurrency behavior for all providers; observed model-identity drift; agy session-resume semantics; whether Codex CLI sandbox is actually engaged under `exec` in containers without user namespaces.

## 6. Consensus, disagreement, shared-source audit

Consensus across independent sources: headless modes exist and are CI-grade; permission handling is the weak point of unattended runs; agent sandboxes help but are not externally verifiable. Disagreement: none material found. Shared-source risk: most Claude Code blogs restate one Anthropic page; only official docs were counted as evidence.

## 7. Implications for DeleGATE (non-binding)

1. The worker-outcome adjudicator must treat exit 0 + plausible text as *unproven*; require artifact evidence (diff + command results) — this is now backed by named upstream bugs, not just principle.
2. Adapter contract needs per-agent mappings for: final-result extraction, event stream, session resume, permission pre-authorization, and *permission-failure detection* (Copilot/OpenCode deny-or-auto-approve semantics demand explicit post-hoc verification).
3. Agent sandboxes can be recorded as **declared, unverified** isolation evidence only; DeleGATE's verified isolation must come from an envelope DeleGATE controls (namespaces/containers) and verify by canary before dispatch.
4. `--bare`/no-hooks modes and explicit MCP/plugin configs should be the default invocation shape; project-level hooks/skills are untrusted input.
5. ToS status differs per vendor: Antigravity's is explicitly permissive for harness delegation; Anthropic subscription-token use in automation is tied to an individual's plan (org-suitability caveat); OpenAI docs actively steer away from key exposure. Record auth-class per adapter; no blanket assumption.

## 8. Validation backlog

| # | Item | Method | Expected evidence | Priority | Decision impact |
|---|------|--------|-------------------|----------|-----------------|
| V-1 | Confirm exit-0-without-work failure modes per agent | Synthetic task where the required tool is denied; inspect artifacts | Repro or non-repro per agent/version | P0 | Outcome-adjudicator strictness; adapter deny-detection |
| V-2 | Verify agent sandboxes actually activate under headless | Attempt out-of-workspace write under each sandbox mode | Pass/fail per agent | P0 | Whether agent sandbox counts as secondary defense layer |
| V-3 | Resolve OpenCode upstream (sst vs opencode-ai) | Upstream docs, repo history, maintainer statements | Canonical URL recorded | P1 | Adapter target; license audit |
| V-4 | Observed model/effort telemetry per agent | Run with known model pin, compare reported identity | Requested vs observed table | P1 | Fingerprint fields |
| V-5 | Herdr-core as optional supervisor surface | Operate hc with two mock terminals; verify OSC 7501 + child lifecycle | Behavior log | P2 | Runtime-adapter option, not isolation |
| V-6 | Parallel same-agent session isolation | N concurrent headless runs, distinct state dirs | No cross-talk evidence | P1 | MVP concurrency design |

## 9. Charter/decision-register mapping

- Supports charter §4.4 (worker output untrusted) via V-1 findings; §4.1–4.2 (verified isolation, fail-closed) via agent-sandbox non-verifiability; §3.2 (adapter/runtime split) via Herdr analysis; D-007 evidence levels; D-012 outcome adjudication; D-014 extension containment (`--bare` precedent).

## 10. Established vs open

Established: invocation surfaces, output contracts, permission-model shapes, exit-code unreliability, Herdr's role boundaries. Open: all operational behavior (V-1..V-6), provider quota realities, ToS positions requiring owner confirmation (Q-2), OpenCode upstream (V-3).
