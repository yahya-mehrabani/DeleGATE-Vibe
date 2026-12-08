"""Phase 5 orchestrator tests: DAG, selection, policy gating, human acceptance."""

from __future__ import annotations

import time

import pytest

from delegate.adapters import MockAgentAdapter
from delegate.audit import AuditLog
from delegate.diagnostics import EvidenceRecord, EvidenceRegistry
from delegate.events import PolicyDenied
from delegate.isolation import IsolationEnvelope
from delegate.orchestrator import (
    DelegationOrchestrator,
    Stage,
    fingerprint_for,
    order_stages,
)
from delegate.policy import PolicyService
from delegate.supervisor import WorkerSupervisor


@pytest.fixture
def registry(state) -> EvidenceRegistry:
    return EvidenceRegistry(state)


def seed_fresh_security_evidence(registry: EvidenceRegistry, fingerprint: str) -> None:
    registry.record(
        EvidenceRecord(
            fingerprint=fingerprint,
            dimension="security.isolation_verified",
            level="Verified",
            scope="test",
            procedure="namespace envelope canaries",
            result=True,
            timestamp=time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
            environment="test",
        )
    )


@pytest.fixture
def orchestrator(state, audit, registry):
    envelope = IsolationEnvelope(state, backend="namespace")
    policy = PolicyService(max_workers=4)
    supervisor = WorkerSupervisor(envelope, audit, state, grace_s=1.0)
    return DelegationOrchestrator(state, audit, policy, envelope, supervisor, registry)


def _success_stage(sid: str, state, **kwargs) -> Stage:
    def validate() -> str:
        found = any((state / "workspaces" / sid).glob("*/artifact.txt"))
        return "pass" if found else "artifact missing"

    kwargs.setdefault("validation", validate)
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


def test_single_worker_workflow_end_to_end(orchestrator, state, registry):
    stage = _success_stage("solo", state)
    seed_fresh_security_evidence(registry, fingerprint_for(MockAgentAdapter()))
    results = orchestrator.run_plan([stage], {"mock-agent": MockAgentAdapter()})
    assert results["solo"].state == "succeeded"
    assert results["solo"].agent == "mock-agent"
    assert "validation_report" in results["solo"].evidence
    decided = orchestrator.decide("solo", accept=True, reason="human reviewed diff")
    assert decided.state == "accepted"
    assert decided.decision_reason == "human reviewed diff"


def test_dependency_failure_blocks_downstream(orchestrator, state, registry):
    upstream = Stage(
        id="up", prompt="p", candidates=["mock-agent"], pin="mock-agent",
        validation=lambda: "always fails",
    )
    downstream = Stage(
        id="down", prompt="p", candidates=["mock-agent"], depends_on=["up"],
    )
    seed_fresh_security_evidence(registry, fingerprint_for(MockAgentAdapter()))
    results = orchestrator.run_plan([upstream, downstream], {"mock-agent": MockAgentAdapter()})
    assert results["up"].state == "failed"
    assert results["down"].state == "blocked"
    assert "dependencies_not_succeeded" in (results["down"].skipped_reason or "")


def test_policy_refusal_on_stale_evidence(orchestrator, state):
    stage = _success_stage("stale", state)
    results = orchestrator.run_plan([stage], {"mock-agent": MockAgentAdapter()})
    assert results["stale"].state == "blocked"
    assert "E_STALE_SECURITY_EVIDENCE" in (results["stale"].skipped_reason or "")


def test_two_same_agent_workers_parallel(orchestrator, state, registry):
    seed_fresh_security_evidence(registry, fingerprint_for(MockAgentAdapter()))
    results = orchestrator.run_plan(
        [_success_stage("w1", state), _success_stage("w2", state)],
        {"mock-agent": MockAgentAdapter()},
        max_parallel=2,
    )
    assert results["w1"].state == "succeeded"
    assert results["w2"].state == "succeeded"
    assert results["w1"].attempt != results["w2"].attempt
    assert results["w1"].isolation_id != results["w2"].isolation_id


def test_human_rejection_recorded(orchestrator, state, registry, audit):
    seed_fresh_security_evidence(registry, fingerprint_for(MockAgentAdapter()))
    stage = _success_stage("reject-me", state)
    orchestrator.run_plan([stage], {"mock-agent": MockAgentAdapter()})
    decided = orchestrator.decide("reject-me", accept=False, reason="diff incorrect")
    assert decided.state == "rejected"
    with pytest.raises(KeyError):
        orchestrator.decide("never-ran", accept=True, reason="x")
    decisions = [
        line for line in audit.path.read_text(encoding="utf-8").splitlines()
        if "human_decision" in line
    ]
    assert decisions and "diff incorrect" in decisions[-1]


def test_policy_denial_is_exception_backed():
    policy = PolicyService(max_workers=0)
    with pytest.raises(PolicyDenied):
        policy.evaluate_dispatch(
            attempt="a", fingerprint="cfg-x", isolation_state="VERIFIED",
            deadline_s=60, security_evidence_fresh=True,
        )
