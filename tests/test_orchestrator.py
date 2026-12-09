"""Phase 5 orchestrator tests: DAG, selection, trust-chain gating, human acceptance."""

from __future__ import annotations

import pytest

from delegate.adapters import MockAgentAdapter
from delegate.audit import AuditLog
from delegate.diagnostics import EvidenceRegistry
from delegate.events import PolicyDenied
from delegate.isolation import IsolationEnvelope
from delegate.orchestrator import (
    DelegationOrchestrator,
    Stage,
    order_stages,
)
from delegate.policy import PolicyService
from delegate.supervisor import WorkerSupervisor


@pytest.fixture
def registry(state) -> EvidenceRegistry:
    return EvidenceRegistry(state)


@pytest.fixture
def orchestrator(state, audit, registry, repo):
    envelope = IsolationEnvelope(state, backend="namespace")
    policy = PolicyService(max_workers=4)
    supervisor = WorkerSupervisor(envelope, audit, state, grace_s=1.0)
    return DelegationOrchestrator(
        state, audit, policy, envelope, supervisor, registry, repo_root=repo
    )


def _success_stage(sid: str, **kwargs) -> Stage:
    kwargs.setdefault("required_artifacts", ["artifact.txt"])
    kwargs.setdefault("validation", lambda: "pass")
    return Stage(id=sid, prompt="produce artifact", candidates=["mock-agent"], **kwargs)


def test_order_stages_topological_and_rejects_cycles():
    a = Stage(id="a", prompt="p", candidates=["mock-agent"])
    b = Stage(id="b", prompt="p", candidates=["mock-agent"], depends_on=["a"])
    c = Stage(id="c", prompt="p", candidates=["mock-agent"], depends_on=["b", "a"])
    assert [s.id for s in order_stages([c, a, b])] == ["a", "b", "c"]
    with pytest.raises(ValueError, match="cycle"):
        order_stages([
            Stage(id="x", prompt="p", candidates=["mock-agent"], depends_on=["y"]),
            Stage(id="y", prompt="p", candidates=["mock-agent"], depends_on=["x"]),
        ])
    with pytest.raises(ValueError, match="unknown stage"):
        order_stages([Stage(id="z", prompt="p", candidates=["mock-agent"], depends_on=["nope"])])


def test_select_candidate_pin_wins_and_rule_fallback(orchestrator):
    adapters = {"mock-agent": MockAgentAdapter()}
    stage = Stage(id="s", prompt="p", candidates=["mock-agent", "ghost"], pin="ghost")
    agent, selection = orchestrator.select_candidate(stage, adapters)
    assert agent is None and "no registered adapter" in selection
    stage.pin = "mock-agent"
    agent, selection = orchestrator.select_candidate(stage, adapters)
    assert agent == "mock-agent" and selection == "pinned:mock-agent"
    stage.pin = None
    stage.candidates = ["ghost", "mock-agent"]
    agent, selection = orchestrator.select_candidate(stage, adapters)
    assert agent == "mock-agent" and selection == "rule:first-available:mock-agent"


def test_single_worker_workflow_end_to_end(orchestrator):
    stage = _success_stage("solo")
    results = orchestrator.run_plan([stage], {"mock-agent": MockAgentAdapter()})
    assert results["solo"].state == "succeeded"
    assert results["solo"].agent == "mock-agent"
    assert "validation_report" in results["solo"].evidence
    assert results["solo"].workspace is not None
    decided = orchestrator.decide(
        "solo", accept=True, reason="human reviewed diff",
        attempt=results["solo"].attempt, workspace=results["solo"].workspace,
    )
    assert decided.state == "accepted"
    assert decided.decision_reason == "human reviewed diff"


def test_evidence_registered_from_actual_verification(orchestrator, registry):
    stage = _success_stage("ev")
    results = orchestrator.run_plan([stage], {"mock-agent": MockAgentAdapter()})
    assert results["ev"].state == "succeeded"
    rec = registry.latest(results["ev"].fingerprint, "security.isolation_verified")
    assert rec is not None and rec.result is True
    assert rec.isolation_id == results["ev"].isolation_id


def test_dependency_failure_blocks_downstream(orchestrator):
    upstream = Stage(
        id="up", prompt="p", candidates=["mock-agent"], pin="mock-agent",
        required_artifacts=["artifact.txt"],
        validation=lambda: "always fails",
    )
    downstream = Stage(
        id="down", prompt="p", candidates=["mock-agent"], depends_on=["up"],
    )
    results = orchestrator.run_plan([upstream, downstream], {"mock-agent": MockAgentAdapter()})
    assert results["up"].state == "failed"
    assert results["down"].state == "blocked"
    assert "dependencies_not_succeeded" in (results["down"].skipped_reason or "")


def test_unverifiable_isolation_blocks_dispatch(orchestrator, state):
    """No verification, no authorization: a FAILED instance blocks before policy."""
    class RecordingPolicy(PolicyService):
        def __init__(self):
            super().__init__(max_workers=4)
            self.evaluated = 0

        def evaluate_dispatch(self, **kwargs):
            self.evaluated += 1
            return super().evaluate_dispatch(**kwargs)

    policy = RecordingPolicy()
    orchestrator.policy = policy
    orchestrator.envelope.backend = "container"
    stage = _success_stage("unverified")
    results = orchestrator.run_plan([stage], {"mock-agent": MockAgentAdapter()})
    assert results["unverified"].state == "blocked"
    assert results["unverified"].skipped_reason == "isolation_verification_failed"
    assert policy.evaluated == 0
    assert policy.active_workers == []
    assert not (state / "workspaces").exists()
    orchestrator.envelope.backend = "namespace"


def test_stage_without_repo_root_is_blocked_not_mkdir(orchestrator, state):
    stage = _success_stage("norepo")
    orchestrator.repo_root = None
    results = orchestrator.run_plan([stage], {"mock-agent": MockAgentAdapter()})
    assert results["norepo"].state == "blocked"
    assert results["norepo"].skipped_reason == "workspace:no_repo_root_configured"
    assert not (state / "workspaces").exists()


def test_two_same_agent_workers_parallel(orchestrator):
    results = orchestrator.run_plan(
        [_success_stage("w1"), _success_stage("w2")],
        {"mock-agent": MockAgentAdapter()},
        max_parallel=2,
    )
    assert results["w1"].state == "succeeded"
    assert results["w2"].state == "succeeded"
    assert results["w1"].attempt != results["w2"].attempt
    assert results["w1"].isolation_id != results["w2"].isolation_id
    assert results["w1"].workspace != results["w2"].workspace
    assert results["w1"].workspace_branch != results["w2"].workspace_branch


def test_human_rejection_recorded(orchestrator, audit):
    stage = _success_stage("reject-me")
    results = orchestrator.run_plan([stage], {"mock-agent": MockAgentAdapter()})
    decided = orchestrator.decide(
        "reject-me", accept=False, reason="diff incorrect", attempt=results["reject-me"].attempt
    )
    assert decided.state == "rejected"
    with pytest.raises(KeyError):
        orchestrator.decide("never-ran", accept=True, reason="x", attempt="a-x")
    decisions = [
        line for line in audit.path.read_text(encoding="utf-8").splitlines()
        if "human_decision" in line
    ]
    assert decisions and "diff incorrect" in decisions[-1]


def test_policy_denial_is_exception_backed():
    from conftest import make_evidence, make_verification

    policy = PolicyService(max_workers=0)
    verification = make_verification()
    evidence = make_evidence("cfg-x", verification)
    with pytest.raises(PolicyDenied):
        policy.evaluate_dispatch(
            attempt="a", fingerprint="cfg-x", verification=verification,
            evidence=evidence, deadline_s=60,
        )
