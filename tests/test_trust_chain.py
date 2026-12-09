"""Trust-chain regression tests (TC-01..TC-07, TIME-01)."""

from __future__ import annotations

import inspect
import os
import platform
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from conftest import make_evidence, make_verification
from delegate.adapters import MockAgentAdapter
from delegate.audit import AuditLog
from delegate.diagnostics import (
    EvidenceRecord,
    EvidenceRegistry,
    evidence_age_s,
    evidence_is_fresh,
)
from delegate.events import Outcome, PolicyDenied
from delegate.fingerprint import canonical_fingerprint
from delegate.isolation import IsolationEnvelope
from delegate.orchestrator import (
    DelegationOrchestrator,
    Stage,
    fingerprint_for,
)
from delegate.policy import PolicyDecision, PolicyService
from delegate.supervisor import TerminalOutcome, WorkerSupervisor

FP = fingerprint_for(
    MockAgentAdapter(), IsolationEnvelope(Path("/nonexistent"), backend="namespace")
)


@pytest.fixture
def registry(state):
    from delegate.diagnostics import EvidenceRegistry

    return EvidenceRegistry(state)


def _stage(sid: str, **kwargs) -> Stage:
    kwargs.setdefault("required_artifacts", ["artifact.txt"])
    kwargs.setdefault("validation", lambda: "pass")
    return Stage(id=sid, prompt="produce artifact", candidates=["mock-agent"], **kwargs)


class RecordingEnvelope:
    def __init__(self, calls, state="VERIFIED"):
        self.calls = calls
        self.state = state
        self.backend = "namespace"
        self.network = "deny"
        self.state_dir = Path(os.environ.get("DELEGATE_TEST_STATE", "/nonexistent"))
        self.instances: dict = {}

    def verify(self):
        self.calls.append("verify")
        return make_verification(state=self.state, isolation_id="iso-order")


class RecordingRegistry:
    def __init__(self, calls, fail=False):
        self.calls = calls
        self.fail = fail

    def record(self, rec):
        if self.fail:
            raise RuntimeError("registry write failed")
        self.calls.append("register_evidence")


class RecordingPolicy:
    def __init__(self, calls):
        self.calls = calls
        self.active_workers: list[str] = []

    def evaluate_dispatch(self, **kwargs):
        self.calls.append("policy")
        return PolicyDecision(request_digest="sha256:test", allow=True, reason_code=None)

    def release(self, attempt):
        self.calls.append("release")


class RecordingSupervisor:
    def __init__(self, calls):
        self.calls = calls

    def run(self, request, **kwargs):
        self.calls.append("spawn")
        return TerminalOutcome(
            attempt=request.attempt, outcome=Outcome.SUCCEEDED, exit_code=0,
            evidence=["validation_report"],
        )


def _recording_orchestrator(state, audit, repo, calls, envelope=None, registry=None,
                            policy=None, supervisor=None):
    return DelegationOrchestrator(
        state, audit,
        policy or RecordingPolicy(calls),
        envelope or RecordingEnvelope(calls),
        supervisor or RecordingSupervisor(calls),
        registry or RecordingRegistry(calls),
        repo_root=repo,
    )


# ---------------------------------------------------------------------------
# TC-01 — No hardcoded VERIFIED input
# ---------------------------------------------------------------------------

def test_tc01_no_hardcoded_verified_state_in_dispatch_paths():
    import delegate.benchmark
    import delegate.orchestrator

    for module in (delegate.orchestrator, delegate.benchmark):
        src = inspect.getsource(module)
        assert "isolation_state" not in src, module.__name__
        assert '"VERIFIED"' not in src, module.__name__
    params = inspect.signature(PolicyService.evaluate_dispatch).parameters
    assert "isolation_state" not in params
    assert "security_evidence_fresh" not in params


# ---------------------------------------------------------------------------
# TC-02 — Verification precedes authorization
# ---------------------------------------------------------------------------

def test_tc02_call_order_verify_evidence_policy_spawn(state, audit, repo):
    calls: list[str] = []
    orch = _recording_orchestrator(state, audit, repo, calls)
    results = orch.run_plan([_stage("order")], {"mock-agent": MockAgentAdapter()})
    assert results["order"].state == "succeeded"
    assert calls == ["verify", "register_evidence", "policy", "spawn", "release"]


def test_tc02_no_spawn_before_verification_and_authorization(state, audit, repo):
    calls: list[str] = []
    orch = _recording_orchestrator(
        state, audit, repo, calls,
        envelope=RecordingEnvelope(calls, state="FAILED"),
    )
    results = orch.run_plan([_stage("nospawn")], {"mock-agent": MockAgentAdapter()})
    assert results["nospawn"].state == "blocked"
    assert "spawn" not in calls
    assert "policy" not in calls


def test_tc02_no_spawn_before_evidence_registration(state, audit, repo):
    calls: list[str] = []
    orch = _recording_orchestrator(
        state, audit, repo, calls, registry=RecordingRegistry(calls, fail=True),
    )
    results = orch.run_plan([_stage("noev")], {"mock-agent": MockAgentAdapter()})
    assert results["noev"].state == "blocked"
    assert "spawn" not in calls
    assert "policy" not in calls


# ---------------------------------------------------------------------------
# TC-04 — Evidence is instance-bound (orchestrator end-to-end side)
# ---------------------------------------------------------------------------

class CapturingPolicy(PolicyService):
    def __init__(self):
        super().__init__(max_workers=4)
        self.captured: list[dict] = []

    def evaluate_dispatch(self, **kwargs):
        self.captured.append(kwargs)
        return super().evaluate_dispatch(**kwargs)


def test_tc04_policy_receives_instance_bound_evidence(state, audit, repo, registry):
    policy = CapturingPolicy()
    envelope = IsolationEnvelope(state, backend="namespace")
    supervisor = WorkerSupervisor(envelope, audit, state, grace_s=1.0)
    orch = DelegationOrchestrator(
        state, audit, policy, envelope, supervisor, registry, repo_root=repo,
    )
    results = orch.run_plan([_stage("bound")], {"mock-agent": MockAgentAdapter()})
    assert results["bound"].state == "succeeded"
    assert len(policy.captured) == 1
    kwargs = policy.captured[0]
    assert kwargs["verification"].state == "VERIFIED"
    assert kwargs["evidence"].isolation_id == kwargs["verification"].isolation_id
    assert kwargs["evidence"].fingerprint == kwargs["fingerprint"]


def test_tc04_preexisting_foreign_evidence_never_used_for_authorization(
    state, audit, repo, registry
):
    registry.record(EvidenceRecord(
        fingerprint=FP, dimension="security.isolation_verified", level="Verified",
        scope="test", procedure="old instance", result=True,
        timestamp=time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        environment="test", isolation_id="iso-foreign",
    ))
    policy = CapturingPolicy()
    envelope = IsolationEnvelope(state, backend="namespace")
    supervisor = WorkerSupervisor(envelope, audit, state, grace_s=1.0)
    orch = DelegationOrchestrator(
        state, audit, policy, envelope, supervisor, registry, repo_root=repo,
    )
    results = orch.run_plan([_stage("foreign")], {"mock-agent": MockAgentAdapter()})
    assert results["foreign"].state == "succeeded"
    used = policy.captured[0]["evidence"]
    assert used.isolation_id != "iso-foreign"
    assert used.isolation_id == results["foreign"].isolation_id


# ---------------------------------------------------------------------------
# TC-05 — Evidence registration failure fails closed
# ---------------------------------------------------------------------------

class FailingRegistry(EvidenceRegistry):
    def record(self, rec):
        raise RuntimeError("registry write failed")


def test_tc05_registration_failure_blocks_dispatch(state, audit, repo):
    policy = CapturingPolicy()
    envelope = IsolationEnvelope(state, backend="namespace")
    supervisor = WorkerSupervisor(envelope, audit, state, grace_s=1.0)

    class SpySupervisor(WorkerSupervisor):
        def run(self, request, **kwargs):
            raise AssertionError("spawn attempted without authorization")

    orch = DelegationOrchestrator(
        state, audit, policy, envelope, SpySupervisor(envelope, audit, state),
        FailingRegistry(state), repo_root=repo,
    )
    results = orch.run_plan([_stage("regfail")], {"mock-agent": MockAgentAdapter()})
    assert results["regfail"].state == "blocked"
    assert results["regfail"].skipped_reason == "evidence_registration_failed"
    assert policy.captured == []
    assert policy.active_workers == []


# ---------------------------------------------------------------------------
# TC-06 — Stale / foreign / quality evidence does not authorize
# ---------------------------------------------------------------------------

def test_tc06_expired_evidence_rejected(registry):
    stale = make_evidence(FP, make_verification(isolation_id="iso-exp"))
    stale.timestamp = (
        (datetime.now(timezone.utc) - timedelta(hours=25)).strftime("%Y-%m-%dT%H:%M:%SZ")
    )
    registry.record(stale)
    assert registry.security_evidence_for(FP, "iso-exp") is None
    assert registry.security_evidence_fresh(FP) is False


def test_tc06_fresh_timestamp_from_earlier_instance_rejected(registry):
    fresh_other_instance = make_evidence(FP, make_verification(isolation_id="iso-earlier"))
    registry.record(fresh_other_instance)
    assert registry.security_evidence_for(FP, "iso-current") is None


def test_tc06_quality_result_cannot_refresh_security_evidence(registry):
    verification = make_verification(isolation_id="iso-q")
    quality = EvidenceRecord(
        fingerprint=FP, dimension="quality.benchmark_pass", level="Observed",
        scope="test", procedure="benchmark trial", result=True,
        timestamp=time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        environment="test", isolation_id=verification.isolation_id,
    )
    registry.record(quality)
    assert registry.latest(FP, "quality.benchmark_pass") is not None
    assert registry.security_evidence_fresh(FP) is False


def test_tc06_policy_rejects_instance_mismatched_evidence():
    policy = PolicyService()
    verification_b = make_verification(isolation_id="iso-b")
    with pytest.raises(PolicyDenied):
        policy.evaluate_dispatch(
            attempt="a", fingerprint=FP, verification=verification_b,
            evidence=make_evidence(FP, make_verification(isolation_id="iso-a")),
            deadline_s=60,
        )


# ---------------------------------------------------------------------------
# TC-07 — Canonical fingerprint consistency
# ---------------------------------------------------------------------------

def test_tc07_fingerprint_canonical_and_consistent():
    adapter = MockAgentAdapter()
    deny_env = IsolationEnvelope(Path("/nonexistent"), backend="namespace", network="deny")
    assert fingerprint_for(adapter, deny_env) == fingerprint_for(adapter, deny_env)
    fields = {
        "agent": adapter.capabilities.agent,
        "agent_version": adapter.capabilities.version,
        "agent_digest": "unknown",
        "model_requested": "default",
        "model_resolved": "unknown",
        "effort": "unknown",
        "invocation_mode": "headless",
        "permission_policy": "unknown",
        "isolation_backend": "namespace",
        "isolation_policy": "net-deny;tmpfs-private",
        "runtime_version": platform.python_version(),
        "os": platform.system(),
        "kernel": platform.release(),
        "extensions_loaded": "unknown",
        "auth_method_class": "none",
    }
    assert canonical_fingerprint(fields) == fingerprint_for(adapter, deny_env)


def test_tc07_mismatched_fingerprint_denied():
    policy = PolicyService()
    verification = make_verification(isolation_id="iso-fp")
    evidence = make_evidence("cfg-differentfingerprint", verification)
    with pytest.raises(PolicyDenied):
        policy.evaluate_dispatch(
            attempt="a", fingerprint=FP, verification=verification,
            evidence=evidence, deadline_s=60,
        )


# ---------------------------------------------------------------------------
# TIME-01 — UTC freshness is timezone-independent
# ---------------------------------------------------------------------------

def test_time01_freshness_is_timezone_independent(monkeypatch):
    if not hasattr(time, "tzset"):
        pytest.skip("time.tzset unavailable on this platform")
    original_tz = os.environ.get("TZ")
    fresh = make_evidence(FP, make_verification(isolation_id="iso-tz"))
    stale = make_evidence(FP, make_verification(isolation_id="iso-tz"))
    stale.timestamp = (
        (datetime.now(timezone.utc) - timedelta(hours=25)).strftime("%Y-%m-%dT%H:%M:%SZ")
    )
    try:
        ages = {}
        for tz in ("UTC", "America/New_York", "Asia/Tokyo"):
            monkeypatch.setenv("TZ", tz)
            time.tzset()
            ages[tz] = evidence_age_s(fresh.timestamp)
            assert evidence_is_fresh(fresh.timestamp) is True
            assert evidence_is_fresh(stale.timestamp) is False
        values = list(ages.values())
        assert all(age is not None and abs(age) < 60 for age in values)
        assert max(values) - min(values) < 1.0
    finally:
        if original_tz is None:
            os.environ.pop("TZ", None)
        else:
            os.environ["TZ"] = original_tz
        time.tzset()
