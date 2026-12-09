# Reliability and Observability

**Status:** proposed

## Reliability rules

- **Timeouts:** every dispatch carries a deadline; expiry triggers SIGTERM → grace → SIGKILL on the
  process group, partial output preserved, outcome `timed_out`.
- **Cancellation:** user/policy cancel follows the same termination ladder; outcome `cancelled`.
- **Reaping:** `waitpid` after every termination; startup failures cleaned; no zombies left.
- **Idempotent retries:** retries create a new attempt with a new idempotency key; duplicate keys refused.
- **Partial results:** preserved and labeled `partial`; never merged with success.
- **Backpressure:** line-buffered incremental parsing with bounded ring buffers; oversized lines
  truncated with a marker; raw stream capped on disk.
- **Restart recovery:** orphaned RUNNING attempts are reaped and marked `unknown` at startup.
- **Provider backpressure (future):** admission control via budget checks; no auto-escalation.

## Observability

- Structured JSONL events with correlation IDs: `task_id`, `stage_id`, `attempt_id`, `worker_id`,
  `process_id`, `workspace_id`, `isolation_id` — emitted at the audit boundary (the only writer).
- Requested vs observed model/effort recorded separately in events and fingerprints (Track A V-4).
- Redaction: single pass at the audit boundary; secret-shaped values from canaries are tested absent.
- Metrics (counters/gauges in-memory, dumped at exit): dispatches, denials by reason, timeouts,
  cancels, reaps, parse errors, buffer truncations.
- Failure classification: `policy_denied`, `isolation_failed`, `spawn_failed`, `parse_error`,
  `timeout`, `cancelled`, `crashed`, `validation_failed`, `unknown`.
- Log levels: `AUDIT` (append-only events), `OPER` (orchestrator decisions), `DBG` (off by default).

## Runbook hooks (Phase 8 scope)

Stuck worker → inspect `isolation_id` + `process_id`, cancel with tree-reap, adjudicate `cancelled`.
Orphans at startup → automatic `unknown` adjudication with interruption timestamp. Corrupted event
log → session marked suspect; events after corruption index quarantined; never silently truncated.
