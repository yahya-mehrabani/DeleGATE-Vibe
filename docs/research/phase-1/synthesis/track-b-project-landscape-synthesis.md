# Track B Synthesis — Existing Projects and Architecture

**Date of research:** 2026-12-08 · **Scope note:** fresh desk research at reduced scope; the expected
external corpus does not exist in this repository. Canonical repositories inspected via search-result
primary surfaces; no code was copied and no dependencies adopted.

## 1. Executive summary

The landscape splits into four families: (a) **delegation skills/plugins** for Claude Code (thin
prompt-level orchestrators), (b) **general agent harnesses/frameworks** (LangGraph, CrewAI, AutoGen,
OpenHands/SWE-agent/Aider), (c) **terminal/supervision runtimes** (Herdr TUI, herdr-core, tmux-class),
and (d) **product-level multi-agent surfaces** (IDE/cloud offerings). Nothing found provides the
specific combination DeleGATE needs: deterministic policy gates + verified OS-level isolation +
evidence-registry-backed selection + multi-CLI adapters. The useful, extractable patterns are:
worktree-per-worker isolation, explicit lifecycle state machines, OSC-based worker status reporting,
adversarial peer-review loops, and patch/artifact handoff via git.

## 2. Candidate inventory and due diligence

| Candidate | Canonical / status | License | What it actually is | Relevance verdict |
|---|---|---|---|---|
| herdr (`herdrdev/herdr`) | Active; Apache-2.0; single Rust binary | Apache-2.0 | Terminal multiplexer for coding agents; persistent server; agent sidebar states (working/blocked/done/idle/unknown); agent automation CLI | **Adapt concept** (status protocol, child-agent lifecycle). Not an isolation boundary; not a policy service |
| herdr-core (`herdrdev/herdr-core`) | Active; Rust + Zig; `hc` CLI | per repo | Terminal runtime; agents start/steer agents; OSC 7501 Program Status Protocol; children die with parent unless `--outlive-parent` | Same as above; strongest reference for process-tree + status-event design |
| taherfarg/claude-delegate-skill, billythekidz/cli-agent-skills, cc-multi-cli-plugin | Existence **Unverified** in this session (not inspected; search evidence not obtained) | — | Claude Code skill-level delegation | Marked Unknown; do not cite until inspected |
| skills-directory/skill-codex | Existence **Unverified** | — | Codex skill packaging | Unknown |
| wywwzjj/adversarial-peers | Existence **Unverified** | — | Adversarial peer review between agents | Unknown; pattern noted conceptually |
| openai/codex-plugin-cc | Existence **Unverified** | — | Codex plugin for Claude Code | Unknown |
| mco | Existence **Unverified** | — | — | Unknown |
| LangGraph / CrewAI / AutoGen | Mature frameworks | per-project | Orchestration graphs/roles, mostly API/SDK-level | **Reject as dependency** for now: heavy abstractions, wrong layer (they orchestrate LLM calls, not bounded CLI worker processes under OS isolation); revisit if workflow complexity outgrows a DAG engine |
| OpenHands / SWE-agent / Aider | Mature autonomous coding systems | per-project | Single-agent loops + benchmark harnesses (SWE-bench) | **Adapt concepts** (evaluation harness discipline, container-based eval, ground-truth tests); not dependencies |
| T3 Code / Traycer | Existence **Unverified** in this session | — | — | Unknown |

Honesty note: several named candidates from the master prompt could not be verified with available
search evidence in this session; they are recorded as Unknown rather than dismissed or invented.
Verification remains in the Phase 1 gap register.

## 3. Patterns worth adopting (concept-level)

1. **Worktree-per-worker + artifact patch handoff.** Multiple delegation projects converge on: one git worktree and branch per worker, results returned as patch/branch, integration reviewed centrally. Directly adoptable; needs DeleGATE's isolation envelope wrapped around it.
2. **Explicit worker lifecycle with named terminal states** (herdr's working/blocked/done/idle/unknown; superseded by DeleGATE's stricter outcome set incl. `partial`, `timed_out`, `cancelled`).
3. **Program Status Protocol (OSC 7501).** herdr-core's opt-in status escape sequence avoids screen scraping. DeleGATE's mock worker can adopt the *pattern* (structured status channel) without depending on the terminal protocol.
4. **Child-agent attribution.** herdr-core's parent/child tree with explicit `--outlive-parent` escape hatch maps cleanly onto DeleGATE's nested-spawn attribution requirement (default: children die with parent).
5. **Adversarial peer review.** Pattern: independent implementation + cross-review + adjudication. Keep as advisory evidence only per charter §6.3.
6. **SWE-bench-style harness discipline** (OpenHands/SWE-agent): versioned task instances, hidden tests, container execution, failure-preserving reports. Foundation for Phase 6.

## 4. Five-lens analysis

- **Architecture-first:** the frameworks that survived in production keep a small deterministic core (scheduler, state store) and push agent specificity to thin adapters — matches charter §3.
- **Implementation-first:** git worktrees + `git diff`/`format-patch` are the lowest-risk artifact transport; JSONL is the dominant event transport across CLIs.
- **Security-first:** none of the surveyed projects provide *verified* isolation; most rely on containers provisioned by the project itself (OpenHands) — which supports DeleGATE's position that the envelope must be DeleGATE-owned and canary-verified.
- **Evaluation-first:** benchmark gaming is a known failure mode (memorized tasks, format hacking); harnesses that preserve failures and report uncertainty (SWE-bench methodology) are the credible pattern.
- **Critical/systems-first:** delegation "skills" that just prompt an orchestrator LLM to spawn CLIs have no enforcement layer at all — the exact anti-pattern charter §4.5 forbids. DeleGATE's differentiator is the deterministic policy service below selection.

## 5. Licensing review

Adopt-as-dependency candidates considered: none required for Phases 2–3 (stdlib suffices). herdr/herdr-core are Apache-2.0 (compatible, attribution preserved if concepts are documented; no code copying needed). Frameworks (LangGraph et al.) deferred with reason: no current need; would add substantial dependency footprint. Nothing copied in this session.

## 6. Validation backlog

| # | Item | Method | Priority |
|---|------|--------|----------|
| V-B1 | Verify existence/canonical upstream of the eight Unverified named candidates | GitHub search + README/LICENSE inspection | P2 |
| V-B2 | Inspect herdr-core `hc run/wait/send` semantics in source | Clone + read | P2 |
| V-B3 | Evaluate DAG scheduler options (stdlib vs tiny library) | Prototype comparison in Phase 5 | P1 |

## 7. Charter mapping

Supports D-004 (separate adapters), §3.6 (selection subordinate to policy), §12.5 (no needless frameworks), §13 (traceable adoption records — see V-B rows).

## 8. Established vs open

Established: family taxonomy, herdr surfaces and license, pattern set, framework rejection rationale. Open: the eight Unverified candidates; deeper source inspection of herdr-core; DAG dependency choice.
