# Phase 1 — Evidence and Gap Register

**Date:** 2026-12-08. Every material claim in the Track syntheses is labeled there; this register
lists gaps and their disposition. Evidence levels: Verified / Corroborated / Declared / Observed /
Inferred / Unknown / Contradicted.

## Gaps

| ID | Gap | Level | Why it matters | Disposition |
|----|-----|-------|----------------|-------------|
| G-1 | No operational verification of any agent (no CLIs installed on host) | Unknown | All agent support claims remain Unverified | Blocked by B-1/B-2; mock-driven work proceeds |
| G-2 | Expected 33-report research corpus absent from repo | Observed (absence) | Prior syntheses cannot be audited | Recorded; fresh research produced; nothing fabricated |
| G-3 | OpenCode canonical upstream (sst/opencode vs opencode-ai/opencode) | Contradicted/Unknown | Adapter target and license audit | V-B1 follow-up |
| G-4 | Eight named projects unverifiable this session (claude-delegate-skill, cli-agent-skills, skill-codex, adversarial-peers, codex-plugin-cc, mco, T3 Code, Traycer) | Unknown | Potential pattern sources | Deferred with reason: no search evidence obtained; will verify before any adoption |
| G-5 | "SubQ decision-model playground" unverifiable | Unknown | Selector research input | Deferred; not adopted |
| G-6 | Antigravity ToS clause text quoted only via secondary sources | Declared | Delegation-permission posture | Owner/legal to confirm against primary ToS before relying on it |
| G-7 | Codex sandbox internals and per-OS agy sandbox backends | Declared | Whether agent sandbox counts as secondary layer | V-2 when agents installable |
| G-8 | Provider quota-pool behavior under parallel workers | Unknown | Concurrency ceilings, budget admission | Live diagnostics only |
| G-9 | No subagent facility in this toolchain | Observed | Master prompt's subagent strategy | Sequential fallback per master prompt §2.2; recorded in ledger |

## Strongest verified items (for traceability)

- Claude Code headless flags and background-work/exit-0 caveat — official docs (code.claude.com/docs/en/headless), retrieved 2026-12-08.
- Codex `exec` default read-only sandbox, stderr/stdout split, git-repo requirement, key-exposure warnings — developers.openai.com/codex (noninteractive, agent-approvals-security), retrieved 2026-12-08.
- agy `-p` stdout/stderr split, no silent model fallback, headless cached credentials — antigravity.google/docs/cli/headless, retrieved 2026-12-08.
- agy silent-decline/exit-0 issue — upstream issue #76 as documented by agy-headless-bridge README (corroborating project), retrieved 2026-12-08.
- Copilot CLI env-token precedence and headless-risk warning — docs.github.com Copilot CLI pages, retrieved 2026-12-08.
- herdr / herdr-core surfaces, licenses (Apache-2.0), OSC 7501, child-agent lifecycle — github.com/herdrdev/* and herdr.dev, retrieved 2026-12-08.
