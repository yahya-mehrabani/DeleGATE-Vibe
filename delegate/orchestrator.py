"""Phase 5 — delegation MVP orchestrator (C-001, C-003, C-004).

Bounded, user-authored stage DAG. Candidate selection is manual-pin-first with a
transparent deterministic fallback; every dispatch passes the deterministic policy
service and runs inside a VERIFIED isolation instance. Worker output is untrusted:
terminal states come from adjudication, and acceptance/rejection is an explicit
human decision recorded here. No LLM selector exists in the MVP.
"""

from __future__ import annotations

import threading
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Optional

import platform

from .adapters import AgentAdapter
from .audit import AuditLog
from .diagnostics import EvidenceRegistry
from .events import Outcome, PolicyDenied, SpawnRequest
from .fingerprint import canonical_fingerprint
from .isolation import IsolationEnvelope
from .policy import PolicyService
from .supervisor import TerminalOutcome, WorkerSupervisor

TERMINAL_STATES = (
    "accepted", "rejected", "blocked", "failed", "partial", "cancelled", "timed_out",
)

OUTCOME_TO_STATE = {
    Outcome.SUCCEEDED: "succeeded",
    Outcome.FAILED: "failed",
    Outcome.BLOCKED: "blocked",
    Outcome.PARTIAL: "partial",
    Outcome.CANCELLED: "cancelled",
    Outcome.TIMED_OUT: "timed_out",
    Outcome.UNKNOWN: "unknown",
}


@dataclass
class Stage:
    """A user-authored unit of delegated work. Stages own no runtime semantics."""

    id: str
    prompt: str
    candidates: list[str]
    depends_on: list[str] = field(default_factory=list)
    pin: Optional[str] = None
    required_artifacts: list[str] = field(default_factory=list)
    validation: Optional[Callable[[], str]] = None
    deadline_s: int = 300


@dataclass
class StageResult:
    stage: str
    attempt: str
    agent: Optional[str]
    selection: str
    fingerprint: str
    isolation_id: Optional[str]
    state: str
    exit_code: Optional[int] = None
    evidence: list[str] = field(default_factory=list)
    decision_reason: Optional[str] = None
    skipped_reason: Optional[str] = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "stage": self.stage,
            "attempt": self.attempt,
            "agent": self.agent,
            "selection": self.selection,
            "fingerprint": self.fingerprint,
            "isolation_id": self.isolation_id,
            "state": self.state,
            "exit_code": self.exit_code,
            "evidence": self.evidence,
            "decision_reason": self.decision_reason,
            "skipped_reason": self.skipped_reason,
        }


def order_stages(stages: list[Stage]) -> list[Stage]:
    """Deterministic topological order; rejects cycles and unknown dependencies."""
    by_id = {s.id: s for s in stages}
    if len(by_id) != len(stages):
        raise ValueError("duplicate stage ids")
    ordered: list[Stage] = []
    done: set[str] = set()
    in_progress: set[str] = set()

    def visit(stage: Stage) -> None:
        if stage.id in done:
            return
        if stage.id in in_progress:
            raise ValueError(f"dependency cycle involving {stage.id!r}")
        in_progress.add(stage.id)
        for dep in stage.depends_on:
            if dep not in by_id:
                raise ValueError(f"stage {stage.id!r} depends on unknown stage {dep!r}")
            visit(by_id[dep])
        in_progress.discard(stage.id)
        done.add(stage.id)
        ordered.append(stage)

    for stage in stages:
        visit(stage)
    return ordered


def fingerprint_for(
    adapter: AgentAdapter, isolation_policy: str = "net-deny;tmpfs-private"
) -> str:
    caps = adapter.capabilities
    return canonical_fingerprint(
        {
            "agent": caps.agent,
            "agent_version": caps.version,
            "agent_digest": "unknown",
            "model_requested": getattr(adapter, "model", None) or "default",
            "model_resolved": "unknown",
            "effort": "unknown",
            "invocation_mode": "headless",
            "permission_policy": "external-envelope",
            "isolation_backend": "namespace",
            "isolation_policy": isolation_policy,
            "runtime_version": platform.python_version(),
            "os": platform.system(),
            "kernel": platform.release(),
            "extensions_loaded": [],
            "auth_method_class": "none",
        }
    )


class DelegationOrchestrator:
    """Coordinates a bounded stage DAG through policy, isolation, and supervision."""

    def __init__(
        self,
        state_dir: Path,
        audit: AuditLog,
        policy: PolicyService,
        envelope: IsolationEnvelope,
        supervisor: WorkerSupervisor,
        registry: EvidenceRegistry,
    ):
        self.state_dir = Path(state_dir)
        self.audit = audit
        self.policy = policy
        self.envelope = envelope
        self.supervisor = supervisor
        self.registry = registry
        self.results: dict[str, StageResult] = {}
        self._lock = threading.Lock()

    def select_candidate(
        self, stage: Stage, adapters: dict[str, AgentAdapter]
    ) -> tuple[Optional[str], str]:
        """Manual pin wins; otherwise first candidate whose adapter is available."""
        if stage.pin is not None:
            if stage.pin not in adapters:
                return None, f"pinned agent {stage.pin!r} has no registered adapter"
            return stage.pin, f"pinned:{stage.pin}"
        for agent_id in stage.candidates:
            adapter = adapters.get(agent_id)
            if adapter is not None and getattr(adapter, "available", True):
                return agent_id, f"rule:first-available:{agent_id}"
        return None, "rule:no-available-candidate"

    def run_stage(
        self,
        stage: Stage,
        adapters: dict[str, AgentAdapter],
        isolation_policy: str = "net-deny;tmpfs-private",
    ) -> StageResult:
        attempt = f"{stage.id}-{time.strftime('%Y%m%dT%H%M%S', time.gmtime())}"
        agent_id, selection = self.select_candidate(stage, adapters)
        if agent_id is None:
            return StageResult(
                stage=stage.id, attempt=attempt, agent=None, selection=selection,
                fingerprint="none", isolation_id=None, state="blocked",
                skipped_reason=selection,
            )
        adapter = adapters[agent_id]
        fp = fingerprint_for(adapter, isolation_policy)

        try:
            self.policy.evaluate_dispatch(
                attempt=attempt,
                fingerprint=fp,
                isolation_state="VERIFIED",
                deadline_s=stage.deadline_s,
                wants_network=False,
                security_evidence_fresh=self.registry.security_evidence_fresh(fp),
            )
        except PolicyDenied as exc:
            self.audit.emit("policy_denied", attempt, {"reason_code": exc.reason_code})
            return StageResult(
                stage=stage.id, attempt=attempt, agent=agent_id, selection=selection,
                fingerprint=fp, isolation_id=None, state="blocked",
                skipped_reason=f"policy:{exc.reason_code}",
            )

        ver = self.envelope.verified_instance()
        self.supervisor.envelope = self.envelope
        workspace = self.state_dir / "workspaces" / stage.id / attempt
        workspace.mkdir(parents=True, exist_ok=True)
        home = self.state_dir / "homes" / stage.id / attempt
        home.mkdir(parents=True, exist_ok=True)

        request: SpawnRequest = adapter.build_spawn(
            attempt=attempt, cwd=str(workspace),
            task={"prompt": stage.prompt}, deadline_s=stage.deadline_s,
        )
        request.isolation_id = ver.isolation_id
        outcome: TerminalOutcome = self.supervisor.run(
            request,
            validation=stage.validation,
            required_artifacts=stage.required_artifacts,
            event_mapper=getattr(adapter, "map_line", None)
            if hasattr(adapter, "map_line") else None,
            home_dir=str(home),
        )
        self.policy.release(attempt)
        with self._lock:
            self.audit.emit("stage_terminal", attempt, outcome.to_dict())
        return StageResult(
            stage=stage.id,
            attempt=attempt,
            agent=agent_id,
            selection=selection,
            fingerprint=fp,
            isolation_id=ver.isolation_id,
            state=OUTCOME_TO_STATE[outcome.outcome],
            exit_code=outcome.exit_code,
            evidence=outcome.evidence,
        )

    def run_plan(
        self,
        stages: list[Stage],
        adapters: dict[str, AgentAdapter],
        isolation_policy: str = "net-deny;tmpfs-private",
        max_parallel: int = 2,
    ) -> dict[str, StageResult]:
        """Execute the DAG. A stage whose dependencies did not succeed is blocked.

        Independent stages run concurrently, bounded by ``max_parallel``; results
        are merged under a lock so workers never share mutable state.
        """
        ordered = order_stages(stages)
        pending = {s.id: s for s in ordered}
        results: dict[str, StageResult] = {}

        while pending:
            ready = [
                s for s in ordered
                if s.id in pending
                and all(results.get(d) and results[d].state == "succeeded"
                        for d in s.depends_on)
            ]
            if not ready:
                for sid, stage in pending.items():
                    missing = [
                        d for d in stage.depends_on
                        if results.get(d) is None or results[d].state != "succeeded"
                    ]
                    results[sid] = StageResult(
                        stage=sid, attempt=f"{sid}-n/a", agent=None,
                        selection="dependency", fingerprint="none", isolation_id=None,
                        state="blocked",
                        skipped_reason=f"dependencies_not_succeeded:{','.join(missing)}"
                        if missing else "no_dispatchable_stage",
                    )
                break

            with ThreadPoolExecutor(max_workers=max_parallel) as pool:
                futures = {
                    pool.submit(self.run_stage, stage, adapters, isolation_policy): stage
                    for stage in ready
                }
                for future, stage in futures.items():
                    results[stage.id] = future.result()
            for stage in ready:
                pending.pop(stage.id, None)

        with self._lock:
            self.results.update(results)
        return results

    def decide(self, stage_id: str, accept: bool, reason: str) -> StageResult:
        """Explicit human decision; recorded, never inferred from exit codes."""
        result = self.results.get(stage_id)
        if result is None:
            raise KeyError(f"no result recorded for stage {stage_id!r}")
        if accept:
            if result.state not in ("succeeded", "partial"):
                raise ValueError(
                    f"cannot accept stage {stage_id!r} in state {result.state!r}"
                )
            result.state = "accepted"
        else:
            result.state = "rejected"
        result.decision_reason = reason
        self.audit.emit(
            "human_decision", result.attempt,
            {"stage": stage_id, "accepted": accept, "reason": reason},
        )
        return result
