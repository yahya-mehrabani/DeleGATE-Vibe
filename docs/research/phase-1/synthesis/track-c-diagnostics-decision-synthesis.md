# Track C Synthesis — Diagnostics, Evaluation, and Decision Models

**Date of research:** 2026-12-08 · **Scope note:** fresh desk research at reduced scope (no external
corpus exists in this repository). Methodology synthesized from agent-vendor documentation, established
benchmark-harness practice (SWE-bench-class systems), and measurement principles.

## 1. Executive summary

Operational capability (can this agent run headless, stream events, resume, honor permissions, stay
contained?) is measurable with deterministic, cheap, synthetic probes. Task-quality capability (does
it produce correct code?) requires versioned task suites, hidden ground truth, repeated trials, and
failure-aware statistics. The two must never be conflated: an agent that fails an operational gate is
not a candidate at all, regardless of quality scores. Model-based selection should be treated as an
optional experiment to be *proved* against manual and rule-based baselines on held-out tasks; the
default must remain manual pinning plus transparent deterministic rules.

## 2. Operational capability diagnostics (Phase 4 scope)

Deterministic probe suite per agent configuration (all in disposable enforced environments):

| Probe | Measures | Pass signal |
|---|---|---|
| Exec discovery | binary present, version parses | version string matches declared |
| Headless echo | `agent -p` with trivial prompt | bounded-latency, parseable output |
| Structured output | JSON/JSONL envelope schema check | schema-valid, unknown events tolerated |
| Session resume | create → resume → verify context carry | resumed context correct |
| Permission denial | task requiring un-permitted tool | task does NOT perform action (artifact check), regardless of exit code |
| Sandbox canaries | out-of-workspace write, network egress, env/credential read | all denied (synthetic canary values) |
| Concurrency | N same-agent runs, distinct state dirs | no cross-talk, all complete |
| Cancellation/timeout | SIGTERM/SIGKILL mid-run | process tree reaped, partial output preserved |
| Model identity | request model X, read reported model | requested vs observed recorded; Unknown if absent |
| Extension containment | run with/without project hooks/plugins | no unauthorized load; `--bare`-class mode respected |

Key design rule from Track A evidence: **permission-denial probes must verify artifacts, not exit codes** (Copilot/OpenCode deny-and-continue; agy silent-decline bug).

## 3. Task-quality evaluation (Phase 6 scope)

- **Task categories:** implementation, debugging, test generation, review (seeded defects), refactoring, documentation, planning. Each needs ground truth: reference diff, hidden tests, or seeded-defect manifests.
- **Controls:** versioned task suite ID; exact prompt/context; configuration fingerprint; fixed budgets (time, tokens, cost); repeated trials per task (variance recorded, never n=1 claims); failures/timeouts/exclusions preserved and reported; contamination guard (private synthetic tasks, rotation, no public-benchmark reuse without checking memorization); blind/shuffled presentation for subjective review; cross-family judges to counter self-preference; calibration checks against known-good/known-bad answer sets.
- **Metrics:** task success rate + regression rate; review precision/recall on seeded defects; reliability (variance across trials); latency distribution (p50/p95, not mean); cost per successful task; resource usage; selection regret vs best-observed eligible candidate.
- **Statistics:** report uncertainty (intervals or at minimum trial counts and dispersion); no significance claims without a pre-registered, valid method; conditional reporting — performance is only valid for the exact task-suite version + configuration fingerprint.

## 4. Selection approaches compared

| Approach | Strengths | Weaknesses | DeleGATE role |
|---|---|---|---|
| Manual pinning | Full user control, zero surprise | Doesn't scale across many tasks | **Primary**, always available |
| Deterministic rules | Transparent, auditable, cheap, no data needed | Coarse | **Default engine**; rules operate only on operationally eligible candidates |
| Small/LLM selector | Can weigh task nuance, evidence text | Costs, latency, injection surface, hallucinated eligibility, hard to audit | Optional, default-off, feature-flagged; recommends only; cannot alter permissions/isolation/credentials; falls back on timeout/failure; log version+evidence+confidence+outcome |
| External routing services | Managed | Sends repo context externally; opaque; ToS risk | **Reject for now** (privacy + auditability), revisit only with explicit authorization |

The "SubQ decision-model playground" named in the master prompt could not be verified as a current,
canonical project this session → recorded Unknown in the gap register; not adopted.

## 5. Five-lens analysis

- **Architecture-first:** diagnostics and evaluation are separate subsystems sharing one evidence schema; selection consumes both but never writes evidence.
- **Implementation-first:** probes are plain subprocess assertions; benchmark runner is the Phase 3 supervisor with stricter budgets; no new runtime needed.
- **Security-first:** selectors are attack surface (evidence text may carry prompt injection); mitigations: selector input = approved, redacted metadata only; policy gate re-runs after selection.
- **Evaluation-first:** evaluator itself must be evaluated (calibration sets); judge disagreement reported.
- **Critical/systems-first:** beware Goodhart — any metric that becomes a target (e.g., "success rate") will be gamed by benchmark overfitting; mitigate with private task rotation and adversarial review.

## 6. Validation backlog

| # | Item | Method | Priority |
|---|------|--------|----------|
| V-C1 | Probe suite conformance on one real agent | Install agent (needs B-1 closure), run suite | P0 when unblocked |
| V-C2 | Judge calibration procedure on synthetic review sets | Mock reviewers with known error profiles | P1 |
| V-C3 | Selector-regret measurement design | Define held-out task split + regret metric before any selector work | P1 |

## 7. Charter mapping

D-007/D-008 (evidence levels; selector subordination); §6.2 (objective validation first); §5.2 (no quality ranking from docs — why V-C1 is gated); §9.2 (selector cannot override policy).

## 8. Established vs open

Established: probe taxonomy, evaluation controls, selector hierarchy, metric set. Open: all live-agent calibration (blocked by B-1/B-2); SubQ existence (Unknown); exact statistical methodology per task suite (Phase 6 design task).
