# Assumptions, Blockers, and Unknowns — single source of truth

Updated: 2026-12-08. Rules: unknowns stay Unknown; blockers carry exact unmet preconditions; every
assumption is reversible and has a revisit trigger.

## Working assumptions (conservative, reversible)

| ID | Assumption | Basis | Impact | Revisit trigger |
|----|-----------|-------|--------|-----------------|
| A-1 | Reconstructed `docs/charter.md` / `docs/decision-register.md` may guide engineering as PROPOSED docs; their [HARD] constraints bind interim work | README references them; no owner acceptance exists | ADRs cite them as proposed | Owner review (Q-1) |
| A-2 | ~~This session delivers an uncommitted working tree only~~ **Updated 2026-12-08:** owner explicitly authorized commit + push; delivery via task branch + draft PR | Follow-up instruction granted the D-011 exception | Branch `vibe/delegate-foundation-81a544`; never forced to main | Owner redirects delivery |
| A-3 | Zero live provider spend this session | No budget ceiling defined (Q-4); master prompt prefers mocks | ~~No live diagnostics possible~~ Updated: OpenCode free-model runs report cost:0 with no credentials; usage stays bounded to trivial smoke tests | Owner sets budget + terms answer (Q-2) |
| A-4 | Python 3.12 + pytest chosen for the minimal core | Preinstalled, stdlib `subprocess`/`namespace` fit, greenfield repo has no constraint | Stack choice recorded in ADR-0001 | Owner picks different stack |
| A-5 | unshare-based namespace profile is the only locally verifiable isolation backend | Docker daemon unavailable; bwrap/gVisor absent; userns test passed | Unattended-eligibility evidence limited to namespace profile | Docker/daemon or bwrap becomes available |
| A-6 | Agent CLI behavior claims are desk-research only until operational diagnostics run | No CLIs installed | All agent rows in support matrix = Unverified | Agent CLI installed + diagnostics run |

## External blockers (precise, non-bypassable)

| ID | Blocker | Unmet precondition / proof | Minimum external action | Work unblocked on closure |
|----|---------|---------------------------|------------------------|--------------------------|
| B-1 | Live agent diagnostics & cross-agent delegation cannot run | **Mostly closed 2026-12-08:** opencode v2.4.6 installed, operationally verified headless without auth (cost:0), full diagnostic suite passed in verified isolation incl. session resume. claude/codex/agy/copilot still absent | Remaining: install other candidates if cross-agent comparison/review is wanted | Cross-agent benchmark + adversarial review now the only open part |
| B-2 | Agent authentication & automation terms unresolved | No credentials configured (correctly — none were read); ToS question Q-2 open | Owner confirms permitted auth method + budget (Q-2, Q-4) | Same as B-1 |
| B-3 | Owner acceptance of charter/decision register | No recorded acceptance (documents were never committed) | Owner review of the two PROPOSED drafts | Converts ADRs from proposed to accepted |
| B-4 | No subagent-spawn facility in this toolchain | Tool inventory lacks a spawn tool | None available | Sequential fallback used; noted in ledger |

## Unknowns explicitly tracked (not blockers)

| ID | Unknown | Why not guessable |
|----|---------|-------------------|
| U-1 | Whether Herdr (herdr-core / TUI / app) is maintained and what it actually enforces | Niche project; requires operational probe; desk research inconclusive |
| U-2 | Antigravity CLI (`agy`) headless/structured-output support | Docs sparse; needs installed CLI |
| U-3 | Real-world quota/pool behavior of each provider under parallel workers | Account-specific; observable only live |
| U-4 | Model identity drift per agent version | Requires observed telemetry from installed agents |
| U-5 | OpenCode behavior inside the namespace envelope vs on host (session store resolution) | Resolved 2026-12-08 by observation: absolute-path state under /tmp is namespace-ephemeral; persistent state must live outside /tmp (envelope now fails verification for /tmp state dirs) | — (closed) | — |
