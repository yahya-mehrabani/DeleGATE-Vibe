"""Orchestration lifecycle regression tests (ORCH-01..ORCH-04)."""

from __future__ import annotations

import pytest

from delegate.adapters import MockAgentAdapter
from delegate.audit import AuditLog
from delegate.diagnostics import EvidenceRegistry
from delegate.isolation import IsolationEnvelope
from delegate.orchestrator import DelegationOrchestrator, Stage
from delegate.policy import PolicyService
from delegate.supervisor import WorkerSupervisor


class CountingPolicy(PolicyService):
    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        self.releases: list[str] = []

    def release(self, attempt):
        self.releases.append(attempt)
        super().release(attempt)


class SpySupervisor(WorkerSupervisor):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.spawn_count = 0

    def run(self, request, **kwargs):
        self.spawn_count += 1
        return super().run(request, **kwargs)


class ExplodingSupervisor(WorkerSupervisor):
    def run(self, request, **kwargs):
        raise RuntimeError("supervisor exploded")


class CancellingSupervisor(WorkerSupervisor):
    """Simulates an external cancel racing an in-flight run."""

    def run(self, request, **kwargs):
        self.cancel(request.attempt)
        return super().run(request, **kwargs)


class FailingRegistry(EvidenceRegistry):
    def record(self, rec):
        raise RuntimeError("registry write failed")


def _stage(sid: str, **kwargs) -> Stage:
    kwargs.setdefault("required_artifacts", ["artifact.txt"])
    kwargs.setdefault("validation", lambda: "pass")
    return Stage(id=sid, prompt="produce artifact", candidates=["mock-agent"], **kwargs)


def _orchestrator(state, audit, registry, policy=None, supervisor=None,
                  envelope=None) -> DelegationOrchestrator:
    env = envelope or IsolationEnvelope(state, backend="namespace")
    pol = policy or CountingPolicy(max_workers=4)
    sup = supervisor or SpySupervisor(env, audit, state, grace_s=1.0)
    return DelegationOrchestrator(state, audit, pol, env, sup, registry, repo_root=None)


@pytest.fixture
def registry(state):
    return EvidenceRegistry(state)


def test_orch01_success_releases_slot_exactly_once(state, audit, registry, repo):
    policy = CountingPolicy(max_workers=4)
    orch = _orchestrator(state, audit, registry, policy=policy)
    orch.repo_root = repo
    results = orch.run_plan([_stage("ok")], {"mock-agent": MockAgentAdapter()})
    assert results["ok"].state == "succeeded"
    assert policy.releases == [results["ok"].attempt]
    assert policy.active_workers == []


def test_orch01_supervisor_exception_releases_slot(state, audit, registry, repo):
    policy = CountingPolicy(max_workers=4)
    env = IsolationEnvelope(state, backend="namespace")
    orch = _orchestrator(
        state, audit, registry, policy=policy,
        supervisor=ExplodingSupervisor(env, audit, state, grace_s=1.0), envelope=env,
    )
    orch.repo_root = repo
    results = orch.run_plan([_stage("supboom")], {"mock-agent": MockAgentAdapter()})
    assert results["supboom"].state == "failed"
    assert results["supboom"].skipped_reason == "exception:RuntimeError"
    assert policy.releases == [results["supboom"].attempt]
    assert policy.active_workers == []


def test_orch01_verification_exception_consumes_no_slot(state, audit, registry, repo):
    policy = CountingPolicy(max_workers=4)
    env = IsolationEnvelope(state, backend="namespace")
    env.verify = lambda: (_ for _ in ()).throw(RuntimeError("canary crashed"))
    orch = _orchestrator(state, audit, registry, policy=policy, envelope=env)
    orch.repo_root = repo
    results = orch.run_plan([_stage("verboom")], {"mock-agent": MockAgentAdapter()})
    assert results["verboom"].state in ("blocked", "failed")
    assert policy.releases == []
    assert policy.active_workers == []


def test_orch01_registration_exception_consumes_no_slot(state, audit, registry, repo):
    policy = CountingPolicy(max_workers=4)
    orch = _orchestrator(state, audit, registry, policy=policy)
    orch.repo_root = repo
    orch.registry = FailingRegistry(state)
    results = orch.run_plan([_stage("regboom")], {"mock-agent": MockAgentAdapter()})
    assert results["regboom"].state == "blocked"
    assert results["regboom"].skipped_reason == "evidence_registration_failed"
    assert policy.releases == []
    assert policy.active_workers == []


def test_orch01_timeout_releases_slot(state, audit, registry, repo):
    policy = CountingPolicy(max_workers=4)
    orch = _orchestrator(state, audit, registry, policy=policy)
    orch.repo_root = repo
    stage = _stage("hang", deadline_s=1)
    stage.candidates = ["mock-agent"]
    results = orch.run_plan(
        [stage], {"mock-agent": MockAgentAdapter(mode="hang")}
    )
    assert results["hang"].state == "timed_out"
    assert policy.releases == [results["hang"].attempt]
    assert policy.active_workers == []


def test_orch01_cancel_releases_slot(state, audit, registry, repo):
    policy = CountingPolicy(max_workers=4)
    env = IsolationEnvelope(state, backend="namespace")
    orch = _orchestrator(
        state, audit, registry, policy=policy,
        supervisor=CancellingSupervisor(env, audit, state, grace_s=1.0), envelope=env,
    )
    orch.repo_root = repo
    stage = _stage("cxl", deadline_s=60)
    results = orch.run_plan([stage], {"mock-agent": MockAgentAdapter(mode="hang")})
    assert results["cxl"].state == "cancelled"
    assert policy.releases == [results["cxl"].attempt]
    assert policy.active_workers == []


def test_orch01_policy_denial_consumes_no_slot(state, audit, registry, repo):
    policy = CountingPolicy(max_workers=0)
    orch = _orchestrator(state, audit, registry, policy=policy)
    orch.repo_root = repo
    results = orch.run_plan([_stage("denied")], {"mock-agent": MockAgentAdapter()})
    assert results["denied"].state == "blocked"
    assert "E_BUDGET_EXCEEDED" in (results["denied"].skipped_reason or "")
    assert policy.releases == []
    assert policy.active_workers == []


def test_orch02_stage_exception_does_not_abort_independent_work(
    state, audit, registry, repo
):
    policy = CountingPolicy(max_workers=4)
    orch = _orchestrator(state, audit, registry, policy=policy)
    orch.repo_root = repo
    boom = _stage("boom", validation=lambda: (_ for _ in ()).throw(RuntimeError("kaboom")))
    good = _stage("good")
    dependent = _stage("dep", depends_on=["boom"])
    results = orch.run_plan(
        [boom, good, dependent], {"mock-agent": MockAgentAdapter()}, max_parallel=2
    )
    assert set(results) == {"boom", "good", "dep"}
    assert results["boom"].state == "failed"
    assert results["good"].state == "succeeded"
    assert results["dep"].state == "blocked"
    assert "boom" in (results["dep"].skipped_reason or "")
    assert policy.active_workers == []
    released = set(policy.releases)
    assert len(released) == len([r for r in results.values() if r.attempt in released])
    for attempt in released:
        assert policy.releases.count(attempt) == 1


def test_orch02_failed_stage_cannot_be_recorded_as_succeeded(
    state, audit, registry, repo
):
    orch = _orchestrator(state, audit, registry)
    orch.repo_root = repo
    boom = _stage("boom2", validation=lambda: (_ for _ in ()).throw(RuntimeError("x")))
    results = orch.run_plan([boom], {"mock-agent": MockAgentAdapter()})
    assert results["boom2"].state != "succeeded"
    kinds = {rec["kind"] for rec in audit.read_all()}
    assert "stage_failed" in kinds


def test_orch03_failure_event_is_redacted(state, audit, registry, repo):
    orch = _orchestrator(state, audit, registry)
    orch.repo_root = repo
    boom = _stage(
        "redact",
        validation=lambda: (_ for _ in ()).throw(
            RuntimeError("config token=SYNTH-SECRET-CANARY leaked")
        ),
    )
    results = orch.run_plan([boom], {"mock-agent": MockAgentAdapter()})
    assert results["redact"].state == "failed"
    text = audit.path.read_text(encoding="utf-8")
    assert "SYNTH-SECRET" not in text
    stage_failed = [rec for rec in audit.read_all() if rec["kind"] == "stage_failed"]
    assert stage_failed and stage_failed[-1]["data"]["error_type"] == "RuntimeError"


def test_orch04_keyboard_interrupt_is_not_swallowed(state, audit, registry, repo):
    orch = _orchestrator(state, audit, registry)
    orch.repo_root = repo
    boom = _stage(
        "ki",
        validation=lambda: (_ for _ in ()).throw(KeyboardInterrupt()),
    )
    with pytest.raises(KeyboardInterrupt):
        orch.run_plan([boom], {"mock-agent": MockAgentAdapter()})


def test_orch04_system_exit_is_not_swallowed(state, audit, registry, repo):
    orch = _orchestrator(state, audit, registry)
    orch.repo_root = repo
    boom = _stage(
        "exit",
        validation=lambda: (_ for _ in ()).throw(SystemExit(3)),
    )
    with pytest.raises(SystemExit):
        orch.run_plan([boom], {"mock-agent": MockAgentAdapter()})
