"""H-03 — Decision state transitions and attempt/workspace binding."""

from __future__ import annotations

import pytest

from delegate.adapters import MockAgentAdapter
from delegate.audit import AuditLog
from delegate.diagnostics import EvidenceRegistry
from delegate.isolation import IsolationEnvelope
from delegate.orchestrator import DelegationOrchestrator, Stage, StageResult
from delegate.policy import PolicyService
from delegate.supervisor import WorkerSupervisor


def _stage(sid: str, **kwargs) -> Stage:
    kwargs.setdefault("required_artifacts", ["artifact.txt"])
    kwargs.setdefault("validation", lambda: "pass")
    return Stage(id=sid, prompt="produce artifact", candidates=["mock-agent"], **kwargs)


def _result(stage: str, attempt: str, state: str, workspace="ws/path") -> StageResult:
    return StageResult(
        stage=stage, attempt=attempt, agent="mock-agent", selection="test",
        fingerprint="cfg-x", isolation_id="iso-x", state=state,
        workspace=workspace, workspace_branch=f"delegate/{attempt}",
    )


@pytest.fixture
def orch(state, audit):
    registry = EvidenceRegistry(state)
    envelope = IsolationEnvelope(state, backend="namespace")
    supervisor = WorkerSupervisor(envelope, audit, state, grace_s=1.0)
    return DelegationOrchestrator(
        state, audit, PolicyService(max_workers=4), envelope, supervisor, registry,
        repo_root=None,
    )


def _seed(orch: DelegationOrchestrator, stage: str, state: str, attempt="a-1",
          workspace="ws/path"):
    orch.results[stage] = _result(stage, attempt, state, workspace=workspace)
    return orch.results[stage]


def _human_decisions(audit: AuditLog) -> list[dict]:
    return [rec for rec in audit.read_all() if rec["kind"] == "human_decision"]


@pytest.mark.parametrize("state_name", ["succeeded", "partial"])
def test_h03_accept_and_reject_allowed_from_decidable_states(orch, audit, state_name):
    _seed(orch, "s1", state_name)
    decided = orch.decide("s1", accept=True, reason="ok", attempt="a-1")
    assert decided.state == "accepted"


def test_h03_reject_succeeded_attempt(orch, audit):
    _seed(orch, "s2", "succeeded")
    decided = orch.decide("s2", accept=False, reason="no", attempt="a-1")
    assert decided.state == "rejected"


def test_h03_decisions_denied_for_non_decidable_states(orch, audit):
    for state_name in ("failed", "blocked", "skipped", "cancelled", "timed_out"):
        _seed(orch, f"s-{state_name}", state_name, attempt=f"a-{state_name}")
        with pytest.raises(ValueError):
            orch.decide(f"s-{state_name}", accept=True, reason="x", attempt=f"a-{state_name}")
        with pytest.raises(ValueError):
            orch.decide(f"s-{state_name}", accept=False, reason="x", attempt=f"a-{state_name}")
        assert orch.results[f"s-{state_name}"].state == state_name
    assert _human_decisions(audit) == []


def test_h03_accepted_is_terminal_and_cannot_be_overwritten(orch, audit):
    _seed(orch, "s3", "succeeded")
    orch.decide("s3", accept=True, reason="ok", attempt="a-1")
    for kwargs in ({"accept": True}, {"accept": False}):
        with pytest.raises(ValueError):
            orch.decide("s3", reason="again", attempt="a-1", **kwargs)
    assert orch.results["s3"].state == "accepted"
    assert orch.results["s3"].decision_reason == "ok"
    assert len(_human_decisions(audit)) == 1


def test_h03_rejected_is_terminal_and_cannot_be_overwritten(orch, audit):
    _seed(orch, "s4", "succeeded")
    orch.decide("s4", accept=False, reason="no", attempt="a-1")
    with pytest.raises(ValueError):
        orch.decide("s4", accept=True, reason="flip", attempt="a-1")
    with pytest.raises(ValueError):
        orch.decide("s4", accept=False, reason="again", attempt="a-1")
    assert orch.results["s4"].state == "rejected"
    assert orch.results["s4"].decision_reason == "no"
    assert len(_human_decisions(audit)) == 1


def test_h03_wrong_attempt_id_rejected_without_mutation_or_audit(orch, audit):
    _seed(orch, "s5", "succeeded")
    with pytest.raises(ValueError):
        orch.decide("s5", accept=True, reason="x", attempt="a-OTHER")
    assert orch.results["s5"].state == "succeeded"
    assert orch.results["s5"].decision_reason is None
    assert _human_decisions(audit) == []


def test_h03_wrong_workspace_rejected(orch, audit):
    _seed(orch, "s6", "succeeded", workspace="ws/correct")
    with pytest.raises(ValueError):
        orch.decide(
            "s6", accept=True, reason="x", attempt="a-1", workspace="ws/wrong"
        )
    assert orch.results["s6"].state == "succeeded"
    assert _human_decisions(audit) == []
    decided = orch.decide(
        "s6", accept=True, reason="ok", attempt="a-1", workspace="ws/correct"
    )
    assert decided.state == "accepted"


def test_h03_decision_cannot_apply_to_a_newer_retry(orch, audit):
    orch.results["s7"] = _result("s7", "a-old", "succeeded")
    orch.decide("s7", accept=True, reason="ok", attempt="a-old")
    orch.results["s7"] = _result("s7", "a-new", "succeeded")
    with pytest.raises(ValueError):
        orch.decide("s7", accept=False, reason="stale", attempt="a-old")
    assert orch.results["s7"].state == "succeeded"
    assert orch.results["s7"].attempt == "a-new"


def test_h03_audit_record_carries_attempt_and_workspace(orch, audit):
    _seed(orch, "s8", "succeeded", workspace="ws/review")
    orch.decide("s8", accept=True, reason="ok", attempt="a-1", workspace="ws/review")
    event = _human_decisions(audit)[-1]
    assert event["attempt"] == "a-1"
    assert event["data"]["workspace"] == "ws/review"
    assert event["data"]["workspace_branch"] == "delegate/a-1"


def test_h03_end_to_end_decision_binds_to_recorded_attempt(state, audit, repo):
    registry = EvidenceRegistry(state)
    envelope = IsolationEnvelope(state, backend="namespace")
    supervisor = WorkerSupervisor(envelope, audit, state, grace_s=1.0)
    orch = DelegationOrchestrator(
        state, audit, PolicyService(max_workers=4), envelope, supervisor, registry,
        repo_root=repo,
    )
    results = orch.run_plan([_stage("e2e")], {"mock-agent": MockAgentAdapter()})
    assert results["e2e"].state == "succeeded"
    recorded = results["e2e"]
    decided = orch.decide(
        "e2e", accept=True, reason="ok",
        attempt=recorded.attempt, workspace=recorded.workspace,
    )
    assert decided.state == "accepted"
    with pytest.raises(ValueError):
        orch.decide("e2e", accept=False, reason="flip", attempt=recorded.attempt)
