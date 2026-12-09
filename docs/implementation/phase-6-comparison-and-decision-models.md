# Phase 6 — Comparison, benchmarks, adversarial review, and decision models

- Date: 2026-12-08
- Scope: reproducible benchmark harness with deterministic ground truth; mini-benchmark
  executed against the real agent; decision-model question resolved by deferral.
- Status: **CONDITIONAL PASS** — harness reproducible, failure-aware, provenance-complete;
  only one real agent and trivial tasks measured; no statistical significance claimed.

## What was built

`delegate/benchmark.py`:

- `BenchmarkTask` — category, prompt, deterministic `checker(worktree) -> (ok, detail)`
  ground truth, deadline.
- `BenchmarkRunner` — candidate × task × trial dispatch under policy + verified isolation;
  per-trial workspaces/homes; the checker is wired into supervisor adjudication so the
  terminal outcome is checker-derived, and `passed` additionally requires exit 0 —
  a "successful" self-report with a wrong or missing artifact can never pass.
- `BenchmarkReport` — per-agent aggregate (trials, passed, pass rate, duration
  median/max, outcome histogram) plus EVERY trial record including failures, timeouts,
  parse errors, truncation. Nothing is scored only on successes.
- Exclusion rule: a candidate without fresh security evidence for its fingerprint is
  excluded with an explicit note — never silently skipped (tested).
- `write_report()` — stable JSON (`docs/evaluation/opencode-mini-benchmark.json` for the
  live run; audit events per trial).

## Mini-benchmark result — OpenCode v2.4.6 (Observed, 2026-12-08)

Suite `bench-v1`, 2 tasks × 2 trials, inside canary-verified `net-allow` envelopes:

| Task | Trials | Passed | Outcome | Median duration |
|---|---|---|---|---|
| `file-exact` (create file with exact content) | 2 | 2/2 | succeeded | ~6.4 s |
| `compute-sum` (17+25 exact decimal answer) | 2 | 2/2 | succeeded | ~4.9 s |

- Fingerprint: `cfg-` recorded per trial in the JSON report (net-allow;tmpfs-private).
- **n=2 per task.** This demonstrates the harness, not agent quality. No ranking, no
  "best agent" claim, no significance test — the sample is too small by construction.
- Contamination/leakage controls: trivial synthetic tasks; nothing scored from prompts or
  memory; artifacts checked byte-exactly.

## Selection approaches

1. **Manual pinning** — implemented (Phase 5 `Stage.pin`, highest precedence).
2. **Transparent deterministic rules** — implemented (`first-available` over the
   user-supplied candidate order; selection reason recorded on every result).
3. **Model-based selector** — **deferred, not implemented.** Rationale per Gate 6: no
   evidence of benefit exists (only one agent family is usable; nothing to choose
   between), and a selector that cannot be evaluated against baselines must not ship.
   Charter constraint: any future selector may only recommend operationally eligible
   candidates, can never grant permissions/change isolation/override pins, and would be
   feature-flagged default-off.

## Adversarial review

Cross-agent independent review requires ≥2 agent families and is deferred with the same
evidence gap (B-1). The harness structure (blind artifact checkers, per-trial records,
outcome histograms) is review-ready when a second family is onboarded.

## Gate 6 assessment

- Reproducible, failure-aware, provenance-complete harness: **done (tested).**
- Manual + rule-based baselines measurable: **done** (pass-rate/duration aggregates per
  agent; pins vs rules distinguished in records).
- Blind/adversarial review across families: **deferred** — needs a second real agent.
- Model selector: **deferred with documented reason** (no demonstrated benefit; would
  default off regardless).
