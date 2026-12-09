"""Phase 6 — reproducible benchmark harness with deterministic ground truth.

Tasks carry objective checkers (artifact content, not self-report). Trials are
repeated and ALL outcomes are preserved, including failures and timeouts.
Sample sizes in this MVP are small: reports state n explicitly and never claim
statistical significance. Model-based selection is deliberately not implemented
(no demonstrated benefit; manual pins and transparent rules only — Gate 6).
"""

from __future__ import annotations

import json
import statistics
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Optional

from .adapters import AgentAdapter
from .audit import AuditLog
from .diagnostics import EvidenceRegistry, verify_and_register
from .events import PolicyDenied, SpawnRequest
from .isolation import IsolationEnvelope
from .orchestrator import fingerprint_for
from .policy import PolicyService
from .supervisor import TerminalOutcome, WorkerSupervisor


@dataclass
class BenchmarkTask:
    id: str
    category: str
    prompt: str
    checker: Callable[[Path], tuple[bool, str]]
    deadline_s: int = 180

    def to_dict(self) -> dict[str, Any]:
        return {"id": self.id, "category": self.category, "deadline_s": self.deadline_s}


@dataclass
class TrialRecord:
    agent: str
    task: str
    trial: int
    outcome: str
    exit_code: Optional[int]
    duration_s: float
    fingerprint: str
    passed: bool
    checker_detail: str
    truncated: bool
    parse_error_count: int

    def to_dict(self) -> dict[str, Any]:
        return {
            "agent": self.agent,
            "task": self.task,
            "trial": self.trial,
            "outcome": self.outcome,
            "exit_code": self.exit_code,
            "duration_s": round(self.duration_s, 3),
            "fingerprint": self.fingerprint,
            "passed": self.passed,
            "checker": self.checker_detail,
            "truncated": self.truncated,
            "parse_error_count": self.parse_error_count,
        }


@dataclass
class BenchmarkReport:
    suite_version: str
    trials_per_task: int
    records: list[TrialRecord] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)

    def aggregate(self) -> dict[str, Any]:
        by_agent: dict[str, list[TrialRecord]] = {}
        for rec in self.records:
            by_agent.setdefault(rec.agent, []).append(rec)
        summary: dict[str, Any] = {}
        for agent, recs in sorted(by_agent.items()):
            passed = [r for r in recs if r.passed]
            durations = [r.duration_s for r in recs]
            summary[agent] = {
                "trials": len(recs),
                "passed": len(passed),
                "pass_rate": round(len(passed) / len(recs), 3) if recs else None,
                "duration_median_s": round(statistics.median(durations), 3)
                if durations else None,
                "duration_max_s": round(max(durations), 3) if durations else None,
                "outcomes": {
                    o: sum(1 for r in recs if r.outcome == o)
                    for o in sorted({r.outcome for r in recs})
                },
            }
        return summary

    def to_dict(self) -> dict[str, Any]:
        return {
            "suite_version": self.suite_version,
            "trials_per_task": self.trials_per_task,
            "summary": self.aggregate(),
            "records": [r.to_dict() for r in self.records],
            "notes": self.notes,
        }


def artifact_equals(name: str, expected: str) -> Callable[[Path], tuple[bool, str]]:
    def check(worktree: Path) -> tuple[bool, str]:
        path = worktree / name
        if not path.exists():
            return False, f"missing:{name}"
        content = path.read_text(encoding="utf-8", errors="replace").strip()
        if content == expected:
            return True, "exact-match"
        return False, f"content-mismatch(len={len(content)})"

    return check


class BenchmarkRunner:
    """Runs candidate x task x trial dispatches under policy + verified isolation.

    Each trial follows the same trust chain as orchestrator dispatch: verification
    of a fresh isolation instance, registration of instance-bound evidence, then
    policy authorization before any worker spawn. Policy slots are released exactly
    once via a finally-guarded lifecycle on every exit path.
    """

    def __init__(
        self,
        state_dir: Path,
        audit: AuditLog,
        envelope: IsolationEnvelope,
        registry: EvidenceRegistry,
        suite_version: str = "bench-v1",
        policy: Optional[PolicyService] = None,
    ):
        self.state_dir = Path(state_dir)
        self.audit = audit
        self.envelope = envelope
        self.registry = registry
        self.suite_version = suite_version
        self.policy = policy or PolicyService(max_workers=4, network_permitted=True)

    def _run_one(
        self, agent_id: str, adapter: AgentAdapter, task: BenchmarkTask, trial: int
    ) -> TrialRecord:
        attempt = f"bench-{agent_id}-{task.id}-t{trial}-{time.strftime('%H%M%S')}-{uuid.uuid4().hex}"
        fp = fingerprint_for(adapter, self.envelope)
        workspace = self.state_dir / "bench" / agent_id / task.id / f"t{trial}"
        workspace.mkdir(parents=True, exist_ok=True)
        home = self.state_dir / "bench-homes" / agent_id / task.id / f"t{trial}"
        home.mkdir(parents=True, exist_ok=True)

        ver, evidence, err = verify_and_register(self.envelope, self.registry, fp)
        if err is not None:
            self.audit.emit("benchmark_dispatch_blocked", attempt, {"reason": err})
            return TrialRecord(
                agent=agent_id, task=task.id, trial=trial, outcome="blocked",
                exit_code=None, duration_s=0.0, fingerprint=fp, passed=False,
                checker_detail=err, truncated=False, parse_error_count=0,
            )

        acquired = False
        try:
            self.policy.evaluate_dispatch(
                attempt=attempt,
                fingerprint=fp,
                verification=ver,
                evidence=evidence,
                deadline_s=task.deadline_s,
                wants_network=True,
            )
            acquired = True
            request: SpawnRequest = adapter.build_spawn(
                attempt=attempt, cwd=str(workspace),
                task={"prompt": task.prompt}, deadline_s=task.deadline_s,
            )
            request.isolation_id = ver.isolation_id
            supervisor = WorkerSupervisor(self.envelope, self.audit, self.state_dir, grace_s=2.0)

            def validate() -> str:
                ok, detail = task.checker(workspace)
                return "pass" if ok else detail

            outcome: TerminalOutcome = supervisor.run(
                request,
                validation=validate,
                event_mapper=getattr(adapter, "map_line", None)
                if hasattr(adapter, "map_line") else None,
                home_dir=str(home),
            )
        except PolicyDenied as exc:
            self.audit.emit("policy_denied", attempt, {"reason_code": exc.reason_code})
            return TrialRecord(
                agent=agent_id, task=task.id, trial=trial, outcome="blocked",
                exit_code=None, duration_s=0.0, fingerprint=fp, passed=False,
                checker_detail=f"policy:{exc.reason_code}", truncated=False,
                parse_error_count=0,
            )
        except Exception as exc:
            self.audit.emit(
                "benchmark_trial_failed", attempt,
                {
                    "error_type": type(exc).__name__,
                    "error": self.audit.redact(str(exc))[:200],
                },
            )
            return TrialRecord(
                agent=agent_id, task=task.id, trial=trial, outcome="failed",
                exit_code=None, duration_s=0.0, fingerprint=fp, passed=False,
                checker_detail=f"dispatch_error:{type(exc).__name__}", truncated=False,
                parse_error_count=0,
            )
        finally:
            if acquired:
                try:
                    self.policy.release(attempt)
                except Exception as exc:
                    self.audit.emit(
                        "policy_release_failed", attempt,
                        {
                            "error_type": type(exc).__name__,
                            "error": self.audit.redact(str(exc))[:200],
                        },
                    )

        ok, detail = task.checker(workspace)
        return TrialRecord(
            agent=agent_id,
            task=task.id,
            trial=trial,
            outcome=outcome.outcome.value,
            exit_code=outcome.exit_code,
            duration_s=outcome.duration_s,
            fingerprint=fp,
            passed=ok and outcome.exit_code == 0,
            checker_detail=detail,
            truncated=outcome.truncated,
            parse_error_count=outcome.parse_error_count,
        )

    def run(
        self,
        adapters: dict[str, AgentAdapter],
        tasks: list[BenchmarkTask],
        trials_per_task: int = 2,
        require_fresh_security_evidence: bool = True,
    ) -> BenchmarkReport:
        """Candidates without fresh security evidence for their fingerprint are
        excluded with a recorded note, never silently skipped. This pre-filter is
        fail-closed only and never authorizes: every trial is still dispatched
        through the full verification, instance-bound-evidence, and policy chain."""
        report = BenchmarkReport(
            suite_version=self.suite_version, trials_per_task=trials_per_task,
            notes=[
                f"n={trials_per_task} per task per agent; samples are small, no "
                "statistical significance is claimed",
                "passed is checker-derived (artifact ground truth), never self-report",
            ],
        )
        for agent_id, adapter in adapters.items():
            fp = fingerprint_for(adapter, self.envelope)
            if require_fresh_security_evidence and not self.registry.security_evidence_fresh(fp):
                report.notes.append(
                    f"{agent_id}: excluded — no fresh security evidence for {fp}"
                )
                continue
            for task in tasks:
                for trial in range(1, trials_per_task + 1):
                    rec = self._run_one(agent_id, adapter, task, trial)
                    report.records.append(rec)
                    self.audit.emit("benchmark_trial", f"{agent_id}-{task.id}", rec.to_dict())
        return report


def write_report(report: BenchmarkReport, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(report.to_dict(), indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
