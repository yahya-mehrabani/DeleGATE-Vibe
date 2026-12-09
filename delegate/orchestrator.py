"""Phase 5 — delegation MVP orchestrator (C-001, C-003, C-004).

Bounded, user-authored stage DAG. Candidate selection is manual-pin-first with a
transparent deterministic fallback. Every dispatch follows one trust chain:
canonical fingerprint → C-004 worktree provisioning → verification of a fresh
isolation instance → registration of instance-bound security evidence → policy
authorization → worker spawn. Policy consumes the actual verification result and
registered evidence; no assumed or caller-supplied VERIFIED state exists. Worker
output is untrusted: terminal states come from adjudication, and acceptance/
rejection is an explicit human decision recorded here. No LLM selector exists in
the MVP.
"""

from __future__ import annotations

import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Optional

import platform

from .adapters import AgentAdapter
from .audit import AuditLog
from .diagnostics import EvidenceRegistry, verify_and_register
from .events import Outcome, PolicyDenied, SpawnRequest
from .fingerprint import canonical_fingerprint
from .isolation import IsolationEnvelope, isolation_fingerprint_fields
from .policy import PolicyService
from .supervisor import TerminalOutcome, WorkerSupervisor
from .workspace import Workspace, WorkspaceProvisioner, validate_stage_id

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
    repo_root: Optional[Path] = None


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
    workspace: Optional[str] = None
    workspace_branch: Optional[str] = None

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
            "workspace": self.workspace,
            "workspace_branch": self.workspace_branch,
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


def fingerprint_for(adapter: AgentAdapter, envelope: IsolationEnvelope) -> str:
    """Canonical fingerprint of the effective execution configuration.

    Isolation fields derive from the actual envelope, never from caller-declared
    strings. ``unknown`` marks fields that are genuinely not observed (agent binary
    digest, resolved model, effort, loaded extensions) or not enforced by DeleGATE
    (permission policy is delegated to the external envelope and the CLI's own
    defaults, which are not inspected here).
    """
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
            "permission_policy": "unknown",
            **isolation_fingerprint_fields(envelope),
            "runtime_version": platform.python_version(),
            "os": platform.system(),
            "kernel": platform.release(),
            "extensions_loaded": "unknown",
            "auth_method_class": "none",
        }
    )


class DelegationOrchestrator:
    """Coordinates a bounded stage DAG through policy, isolation, and supervision.

    Policy slots are released exactly once via a finally-guarded lifecycle whenever
    evaluation acquired one; pre-authorization failures never acquire a slot.
    """

    def __init__(
        self,
        state_dir: Path,
        audit: AuditLog,
        policy: PolicyService,
        envelope: IsolationEnvelope,
        supervisor: WorkerSupervisor,
        registry: EvidenceRegistry,
        repo_root: Optional[Path] = None,
        provisioner: Optional[WorkspaceProvisioner] = None,
    ):
        self.state_dir = Path(state_dir)
        self.audit = audit
        self.policy = policy
        self.envelope = envelope
        self.supervisor = supervisor
        self.registry = registry
        self.repo_root = Path(repo_root) if repo_root is not None else None
        self.provisioner = provisioner or WorkspaceProvisioner(self.state_dir)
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

    def _release_workspace_safe(self, repo_root: Path, workspace: Workspace) -> None:
        try:
            self.provisioner.release(repo_root, workspace)
        except Exception as exc:
            self.audit.emit(
                "workspace_release_failed", workspace.owner,
                {
                    "error_type": type(exc).__name__,
                    "error": self.audit.redact(str(exc))[:200],
                },
            )

    def run_stage(
        self,
        stage: Stage,
        adapters: dict[str, AgentAdapter],
    ) -> StageResult:
        try:
            validate_stage_id(stage.id)
        except ValueError as exc:
            return StageResult(
                stage=stage.id, attempt="n/a", agent=None, selection="invalid-stage-id",
                fingerprint="none", isolation_id=None, state="blocked",
                skipped_reason=f"invalid_stage_id:{exc}",
            )
        attempt = f"{stage.id}-{time.strftime('%Y%m%dT%H%M%S', time.gmtime())}-{uuid.uuid4().hex}"
        acquired = False
        workspace: Optional[Workspace] = None
        repo_root = stage.repo_root or self.repo_root
        agent_id: Optional[str] = None
        selection = "n/a"
        fp = "none"
        ver = None
        outcome: Optional[TerminalOutcome] = None
        try:
            agent_id, selection = self.select_candidate(stage, adapters)
            if agent_id is None:
                return StageResult(
                    stage=stage.id, attempt=attempt, agent=None, selection=selection,
                    fingerprint="none", isolation_id=None, state="blocked",
                    skipped_reason=selection,
                )
            adapter = adapters[agent_id]
            fp = fingerprint_for(adapter, self.envelope)

            if repo_root is None:
                return StageResult(
                    stage=stage.id, attempt=attempt, agent=agent_id, selection=selection,
                    fingerprint=fp, isolation_id=None, state="blocked",
                    skipped_reason="workspace:no_repo_root_configured",
                )
            try:
                workspace = self.provisioner.provision(Path(repo_root), attempt)
            except Exception as exc:
                self.audit.emit(
                    "workspace_provisioning_failed", attempt,
                    {
                        "stage": stage.id,
                        "error_type": type(exc).__name__,
                        "error": self.audit.redact(str(exc))[:200],
                    },
                )
                return StageResult(
                    stage=stage.id, attempt=attempt, agent=agent_id, selection=selection,
                    fingerprint=fp, isolation_id=None, state="blocked",
                    skipped_reason="workspace_provision_failed",
                )

            ver, evidence, err = verify_and_register(self.envelope, self.registry, fp)
            if err is not None:
                self._release_workspace_safe(Path(repo_root), workspace)
                self.audit.emit("dispatch_blocked", attempt, {"reason": err})
                return StageResult(
                    stage=stage.id, attempt=attempt, agent=agent_id, selection=selection,
                    fingerprint=fp, isolation_id=ver.isolation_id, state="blocked",
                    skipped_reason=err,
                )

            try:
                self.policy.evaluate_dispatch(
                    attempt=attempt,
                    fingerprint=fp,
                    verification=ver,
                    evidence=evidence,
                    deadline_s=stage.deadline_s,
                    wants_network=False,
                )
            except PolicyDenied as exc:
                self._release_workspace_safe(Path(repo_root), workspace)
                self.audit.emit("policy_denied", attempt, {"reason_code": exc.reason_code})
                return StageResult(
                    stage=stage.id, attempt=attempt, agent=agent_id, selection=selection,
                    fingerprint=fp, isolation_id=ver.isolation_id, state="blocked",
                    skipped_reason=f"policy:{exc.reason_code}",
                )
            acquired = True

            home = self.state_dir / "homes" / stage.id / attempt
            home.mkdir(parents=True, exist_ok=True)
            request: SpawnRequest = adapter.build_spawn(
                attempt=attempt, cwd=str(workspace.worktree),
                task={"prompt": stage.prompt}, deadline_s=stage.deadline_s,
            )
            request.isolation_id = ver.isolation_id
            self.supervisor.envelope = self.envelope
            outcome: TerminalOutcome = self.supervisor.run(
                request,
                validation=stage.validation,
                required_artifacts=stage.required_artifacts,
                event_mapper=getattr(adapter, "map_line", None)
                if hasattr(adapter, "map_line") else None,
                home_dir=str(home),
            )
        except Exception as exc:
            self.audit.emit(
                "stage_failed", attempt,
                {
                    "stage": stage.id,
                    "error_type": type(exc).__name__,
                    "error": self.audit.redact(str(exc))[:200],
                },
            )
            return StageResult(
                stage=stage.id, attempt=attempt,
                agent=agent_id, selection=selection, fingerprint=fp,
                isolation_id=ver.isolation_id if ver is not None else None,
                state="failed",
                skipped_reason=f"exception:{type(exc).__name__}",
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

        if outcome is None:
            raise AssertionError("stage execution ended without a terminal outcome")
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
            workspace=str(workspace.worktree),
            workspace_branch=workspace.branch,
        )

    def run_plan(
        self,
        stages: list[Stage],
        adapters: dict[str, AgentAdapter],
        max_parallel: int = 2,
    ) -> dict[str, StageResult]:
        """Execute the DAG. A stage whose dependencies did not succeed is blocked.

        Independent stages run concurrently, bounded by ``max_parallel``; results
        are merged under a lock so workers never share mutable state. An ordinary
        exception in one stage becomes a terminal failed result for that stage only;
        independent stages still run, and dependents of failed stages are blocked
        with an explicit reason. Process-level signals (KeyboardInterrupt,
        SystemExit) are never converted into stage results.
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
                    pool.submit(self.run_stage, stage, adapters): stage
                    for stage in ready
                }
                for future, stage in futures.items():
                    results[stage.id] = future.result()
            for stage in ready:
                pending.pop(stage.id, None)

        with self._lock:
            self.results.update(results)
        return results

    def decide(
        self,
        stage_id: str,
        accept: bool,
        reason: str,
        attempt: str,
        workspace: Optional[str] = None,
    ) -> StageResult:
        """Explicit human decision, bound to the exact recorded attempt.

        Decidable states are ``succeeded`` and ``partial``; ``accepted`` and
        ``rejected`` are terminal and can never be overwritten. The caller must
        pass the attempt id of the recorded result; a workspace path, when given,
        must match the recorded one. Invalid decisions mutate nothing and leave
        no decision audit event.
        """
        result = self.results.get(stage_id)
        if result is None:
            raise KeyError(f"no result recorded for stage {stage_id!r}")
        if attempt != result.attempt:
            raise ValueError(
                f"decision attempt {attempt!r} does not match recorded attempt "
                f"{result.attempt!r} for stage {stage_id!r}"
            )
        if workspace is not None and workspace != result.workspace:
            raise ValueError(
                f"decision workspace {workspace!r} does not match recorded "
                f"workspace {result.workspace!r} for stage {stage_id!r}"
            )
        if result.state in ("accepted", "rejected"):
            raise ValueError(
                f"stage {stage_id!r} already has a terminal decision "
                f"({result.state!r}); decisions are immutable"
            )
        if result.state not in ("succeeded", "partial"):
            raise ValueError(
                f"cannot decide stage {stage_id!r} in state {result.state!r}"
            )
        result.state = "accepted" if accept else "rejected"
        result.decision_reason = reason
        self.audit.emit(
            "human_decision", result.attempt,
            {
                "stage": stage_id,
                "accepted": accept,
                "reason": reason,
                "workspace": result.workspace,
                "workspace_branch": result.workspace_branch,
            },
        )
        return result
