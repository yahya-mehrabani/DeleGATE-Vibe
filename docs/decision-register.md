# DeleGATE Decision Register

> **Status: PROPOSED — reconstructed draft, awaiting owner review.**
> `README.md` references this document but it was never committed. This register is
> reconstructed from the README's stated principles and roadmap. Statuses:
> `PROPOSED` (default for everything here, since no owner acceptance is on record),
> plus per-decision `basis` and `revisit trigger`. Accepted decisions require an
> explicit owner confirmation recorded in this file.

| ID | Decision | Status | Basis | Alternatives considered | Revisit trigger |
|----|----------|--------|-------|------------------------|-----------------|
| D-001 | License is Apache-2.0; only license-reviewed dependencies/code may be adopted | PROPOSED | `LICENSE` file; README badge | MIT, proprietary | Owner changes license |
| D-002 | Orchestrator is a role; Claude Code is the initial orchestrator for experiments only | PROPOSED | README "Initial direction" | Hard-coding Claude Code as core | First heterogeneous orchestration run |
| D-003 | Initial integration targets: Claude Code, OpenAI Codex CLI, Google Antigravity CLI; Herdr as candidate execution backend | PROPOSED | README "Initial direction" | OpenCode, Copilot CLI, Qwen Code | Diagnostics show an adapter is unviable; better candidate emerges |
| D-004 | Agent adapter and runtime adapter are separate components; workspace provisioner and isolation envelope are further separate | PROPOSED | Charter §3; separation-of-concerns analysis | Monolithic per-agent integration | ADR-level evidence that the split adds cost without benefit |
| D-005 | Unattended dispatch requires verified enforced isolation; fail closed otherwise | PROPOSED | Charter §4.1–4.2 | Best-effort sandboxing with monitoring | Owner explicitly accepts weaker posture (not recommended) |
| D-006 | Phase order follows README roadmap: charter → research → architecture/contracts → execution baseline → diagnostics/profiles → delegation MVP → comparison/decision models → onboarding → release readiness | PROPOSED | README roadmap | Implementation-first ordering | Phase 1/2 evidence shows reordering is justified |
| D-007 | Evidence levels: Verified / Observed / Declared / Inferred / Unknown / Contradicted; claims are fingerprint-scoped and freshness-tracked | PROPOSED | Charter §5 | Binary supported/unsupported | Registry schema ADR |
| D-008 | Selection: manual pinning + transparent deterministic rules first; model-based selectors optional, default-off, subordinate to policy | PROPOSED | Charter §3.5–3.6; roadmap phase 6 | Learned router as primary selector | Phase 6 evidence shows reliable benefit over baselines |
| D-009 | Task decomposition for the MVP is user-authored and bounded; no autonomous LLM decomposition | PROPOSED | Bounded-autonomy principle | LLM-driven planning | MVP validated and demand for auto-decomposition demonstrated |
| D-010 | Primary development/runtime platform is Linux; WSL2 and macOS are best-effort until tested | PROPOSED | Development environment evidence (Debian 13 CI sandbox; original project clues mention WSL Ubuntu) | Windows-native first | Platform acceptance tests on a second OS |
| D-011 | No staging/commit/push/publish/deploy is authorized by any standing instruction; each action needs explicit per-case authorization | PROPOSED | Master execution prompt §1.3.13 | Standing automation authorization | Owner grants explicit authorization |
| D-012 | Terminal outcomes are adjudicated from evidence, never from exit code or self-report alone | PROPOSED | Charter §4.4, §6.4 | Trust agent-reported status | Adversarial testing shows adjudication adds no value (not expected) |
| D-013 | Secrets never enter logs, evidence, fingerprints, or tombstones in any derived form | PROPOSED | Charter §4.6 | Hash-based tombstone references | Cryptographic design review with owner |
| D-014 | Extensions/MCP/plugins/hooks/skills are untrusted by default and contained before use | PROPOSED | Charter §4.7 | Trusting first-party extensions | Per-extension review process defined |

## Open questions requiring owner input (non-blocking for current work)

| Q-ID | Question | Current working assumption | Why it matters |
|------|----------|---------------------------|----------------|
| Q-1 | Are the reconstructed charter and this register acceptable as the authoritative project documents? | Yes, as PROPOSED drafts | All downstream ADRs cite them |
| Q-2 | May subscription-authenticated agent CLIs (e.g. OAuth-cached Claude Code accounts) be used in unattended orchestration, per provider terms? | No — treat as unclear; use mocks/permits until terms are confirmed and recorded | Legal/ToS risk for automated usage |
| Q-3 | What is the default retention policy for raw worker logs and diagnostic artifacts? | Short retention, redacted, user-purgeable | Storage growth, privacy |
| Q-4 | Is there a spending ceiling for live provider calls during diagnostics/benchmarks? | Assume zero: mocks and bounded free-tier/local only | Unbounded paid usage risk |
