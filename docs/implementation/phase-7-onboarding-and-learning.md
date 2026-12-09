# Phase 7 — Agent onboarding, guidance generation, and drift management

- Date: 2026-12-08
- Scope: repeatable onboarding of a new agent/version; guidance proposals; drift and
  evidence-staleness management.
- Status: **CONDITIONAL PASS** — the workflow is implemented and was exercised end-to-end
  for one real agent (OpenCode) and the mock agent; governance hooks (human activation
  approval) are procedural in this MVP, not yet a dedicated CLI.

## Onboarding workflow (as implemented)

1. **Discover** — adapter module locates the binary (`find_opencode()`: PATH, then
   `~/.local/bin`), records version via `--version` (`probe_binary`).
2. **Classify** — `CapabilityDeclaration` captures headless/structured-output/session
   support and sandbox posture as **Declared**; probes upgrade dimensions to **Observed**
   (see `docs/implementation/phase-4-diagnostics-and-profiles.md`).
3. **Register adapter** — `delegate/adapters_opencode.py` adds itself to the `ADAPTERS`
   registry on import; the core never imports vendor modules (ADR-0002 boundary).
4. **Run safe diagnostics** — `scripts/run_diagnostics.py` executes bounded probes inside
   canary-verified isolation; unsupported/unsafe probes fail with precise reasons rather
   than being skipped silently.
5. **Create versioned profile** — `CapabilityProfile` tied to the canonical fingerprint;
   stored as append-only evidence.
6. **Task-quality benchmarks (optional)** — Phase 6 harness under the same controls.
7. **Guidance proposal** — `docs/implementation/agent-inventory-opencode.md` is the
   agent-specific operating document (invocation, event envelope, session semantics,
   permission-relevant observations, limitations). Generated guidance is documentation
   only: it holds no executable authority, cannot change policy/isolation/permissions,
   and is diffable/reviewable in git.
8. **Human approval** — enabling a new adapter in a deployment, permitting network, or
   running unattended dispatch requires explicit owner ratification (charter §13; ADR-0004
   and this MVP are marked PROPOSED pending that review).
9. **Drift monitoring** — every fingerprint dimension (agent version/digest, model,
   effort, invocation mode, permission policy, isolation backend/policy, runtime,
   OS/kernel, extensions, auth class) participates in identity: a relevant change yields a
   new fingerprint, and stale security evidence for the OLD fingerprint can never satisfy
   dispatch checks for the NEW one (`security_evidence_fresh` is fingerprint-keyed).
   Historical records are preserved (append-only registry), never overwritten.

## Verified onboarding example (this repo, 2026-12-08)

OpenCode v2.4.6: installed without credentials (free models, cost 0 observed) → adapter
written → diagnostics probed (6 dimensions, all Observed) → profile keyed by
`cfg-178deaa2d3c90998587d64d0` → agent-specific guidance document written → used by the
Phase 5 orchestrator path and Phase 6 harness. Re-running diagnostics appends new evidence
and preserves the old (idempotent, auditable).

## Unknown/unsupported handling

- Agent not installed → adapter unavailable; selection reports "no available candidate";
  nothing is fabricated.
- Probe not applicable → precise refusal reason recorded (e.g. container backend on this
  host).
- Contradictory evidence → newest record wins for `latest()`, prior records retained with
  provenance; contradictions remain inspectable in the JSONL.

## Gate 7 assessment

- Mock + one real agent onboarded end-to-end: **done.**
- Generated guidance requires review: **procedural (git review) — a dedicated
  proposal/activation CLI is future work.**
- Fingerprint changes invalidate the correct evidence: **tested** (freshness is
  fingerprint-keyed; orchestrator refuses stale evidence).
- Repeated onboarding idempotent/auditable: **done** (append-only registry + audit log).
