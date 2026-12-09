"""Phase 6 benchmark harness tests: ground truth, exclusions, failure preservation."""

from __future__ import annotations

import time

import pytest

from delegate.adapters import MockAgentAdapter
from delegate.audit import AuditLog
from delegate.benchmark import (
    BenchmarkRunner,
    BenchmarkTask,
    artifact_equals,
    write_report,
)
from delegate.diagnostics import EvidenceRecord, EvidenceRegistry
from delegate.isolation import IsolationEnvelope
from delegate.orchestrator import fingerprint_for
from delegate.policy import PolicyService


@pytest.fixture
def runner(state, audit, registry):
    envelope = IsolationEnvelope(state, backend="namespace")
    return BenchmarkRunner(state, audit, envelope, registry)


@pytest.fixture
def registry(state) -> EvidenceRegistry:
    return EvidenceRegistry(state)


def seed_fresh_security_evidence(registry: EvidenceRegistry, fingerprint: str) -> None:
    """Instance-bound seed for the fingerprint-level pre-filter only. Dispatch
    authorization always comes from per-trial verification, never from this seed."""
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
            isolation_id="iso-seed",
        )
    )


def test_artifact_checker_ground_truth(tmp_path):
    check = artifact_equals("out.txt", "PASS")
    assert check(tmp_path) == (False, "missing:out.txt")
    (tmp_path / "out.txt").write_text("PASS\n")
    assert check(tmp_path) == (True, "exact-match")
    (tmp_path / "out.txt").write_text("nope")
    ok, detail = check(tmp_path)
    assert not ok and detail.startswith("content-mismatch")


def test_benchmark_records_failures_and_passes(runner, state, registry):
    seed_fresh_security_evidence(registry, fingerprint_for(MockAgentAdapter(), IsolationEnvelope(state, backend="namespace")))
    tasks = [
        BenchmarkTask(
            id="make-artifact", category="implementation",
            prompt="produce artifact",
            checker=artifact_equals("artifact.txt", "done"),
            deadline_s=60,
        ),
    ]
    report = runner.run(
        {"mock-agent": MockAgentAdapter(mode="success")}, tasks, trials_per_task=2
    )
    assert len(report.records) == 2
    assert all(r.passed for r in report.records)
    assert report.aggregate()["mock-agent"]["pass_rate"] == 1.0

    failing = BenchmarkTask(
        id="fake-success", category="implementation", prompt="self-report only",
        checker=artifact_equals("artifact.txt", "done"), deadline_s=60,
    )
    report2 = runner.run(
        {"mock-agent": MockAgentAdapter(mode="fake_success")}, [failing], trials_per_task=1
    )
    rec = report2.records[0]
    assert not rec.passed
    assert rec.outcome in ("failed", "unknown")
    assert "self-report" not in str(rec.passed)


def test_candidate_without_fresh_evidence_excluded_with_note(runner, registry):
    tasks = [
        BenchmarkTask(
            id="t", category="implementation", prompt="p",
            checker=artifact_equals("artifact.txt", "done"),
        )
    ]
    report = runner.run(
        {"mock-agent": MockAgentAdapter()}, tasks, trials_per_task=1,
        require_fresh_security_evidence=True,
    )
    assert report.records == []
    assert any("excluded" in n for n in report.notes)


def test_report_json_is_stable_and_secret_free(runner, state, registry, tmp_path):
    seed_fresh_security_evidence(registry, fingerprint_for(MockAgentAdapter(), IsolationEnvelope(state, backend="namespace")))
    tasks = [
        BenchmarkTask(
            id="t", category="implementation", prompt="produce artifact",
            checker=artifact_equals("artifact.txt", "done"), deadline_s=60,
        )
    ]
    report = runner.run(
        {"mock-agent": MockAgentAdapter(mode="success")}, tasks, trials_per_task=1
    )
    out = tmp_path / "bench.json"
    write_report(report, out)
    text = out.read_text(encoding="utf-8")
    assert "SYNTH-SECRET" not in text
    assert "fingerprint" in text
    first, second = report.to_dict(), report.to_dict()
    assert first == second


# ---------------------------------------------------------------------------
# BM-01 — benchmark dispatch follows the same trust chain
# ---------------------------------------------------------------------------


class CapturingPolicy(PolicyService):
    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        self.captured: list[dict] = []
        self.releases: list[str] = []

    def evaluate_dispatch(self, **kwargs):
        self.captured.append(kwargs)
        return super().evaluate_dispatch(**kwargs)

    def release(self, attempt):
        self.releases.append(attempt)
        super().release(attempt)


def _task(tid: str = "t") -> BenchmarkTask:
    return BenchmarkTask(
        id=tid, category="implementation", prompt="produce artifact",
        checker=artifact_equals("artifact.txt", "done"), deadline_s=60,
    )


def test_bm01_benchmark_evidence_is_instance_bound_before_policy(state, audit, registry):
    seed_fresh_security_evidence(
        registry, fingerprint_for(MockAgentAdapter(), IsolationEnvelope(state, backend="namespace"))
    )
    policy = CapturingPolicy(max_workers=4, network_permitted=True)
    envelope = IsolationEnvelope(state, backend="namespace")
    runner = BenchmarkRunner(state, audit, envelope, registry, policy=policy)
    report = runner.run(
        {"mock-agent": MockAgentAdapter(mode="success")}, [_task()], trials_per_task=1
    )
    assert len(report.records) == 1 and report.records[0].passed
    assert len(policy.captured) == 1
    kwargs = policy.captured[0]
    assert kwargs["verification"].state == "VERIFIED"
    assert kwargs["evidence"].isolation_id == kwargs["verification"].isolation_id
    assert kwargs["evidence"].fingerprint == kwargs["fingerprint"]
    assert policy.active_workers == []


def test_bm01_benchmark_blocked_when_verification_fails(state, audit, registry):
    seed_fresh_security_evidence(
        registry, fingerprint_for(MockAgentAdapter(), IsolationEnvelope(state, backend="namespace"))
    )
    policy = CapturingPolicy(max_workers=4, network_permitted=True)
    envelope = IsolationEnvelope(state, backend="container")
    runner = BenchmarkRunner(state, audit, envelope, registry, policy=policy)
    report = runner.run(
        {"mock-agent": MockAgentAdapter(mode="success")}, [_task()], trials_per_task=1,
        require_fresh_security_evidence=False,
    )
    rec = report.records[0]
    assert rec.outcome == "blocked"
    assert rec.checker_detail == "isolation_verification_failed"
    assert not rec.passed
    assert policy.captured == []
    assert policy.active_workers == []


def test_bm01_benchmark_releases_slot_on_worker_failure(state, audit, registry):
    seed_fresh_security_evidence(
        registry, fingerprint_for(MockAgentAdapter(), IsolationEnvelope(state, backend="namespace"))
    )
    policy = CapturingPolicy(max_workers=4, network_permitted=True)
    envelope = IsolationEnvelope(state, backend="namespace")
    runner = BenchmarkRunner(state, audit, envelope, registry, policy=policy)
    report = runner.run(
        {"mock-agent": MockAgentAdapter(mode="crash")}, [_task()], trials_per_task=1
    )
    assert report.records[0].outcome == "failed"
    assert len(policy.releases) == 1
    assert policy.active_workers == []


def test_bm01_benchmark_releases_slot_on_dispatch_exception(state, audit, registry):
    seed_fresh_security_evidence(
        registry, fingerprint_for(MockAgentAdapter(), IsolationEnvelope(state, backend="namespace"))
    )
    policy = CapturingPolicy(max_workers=4, network_permitted=True)
    envelope = IsolationEnvelope(state, backend="namespace")
    runner = BenchmarkRunner(state, audit, envelope, registry, policy=policy)

    class ExplodingAdapter(MockAgentAdapter):
        def build_spawn(self, **kwargs):
            raise RuntimeError("adapter exploded")

    report = runner.run(
        {"mock-agent": ExplodingAdapter(mode="success")}, [_task()], trials_per_task=1
    )
    rec = report.records[0]
    assert rec.outcome == "failed"
    assert rec.checker_detail == "dispatch_error:RuntimeError"
    assert policy.active_workers == []
    kinds = {r["kind"] for r in audit.read_all()}
    assert "benchmark_trial_failed" in kinds
