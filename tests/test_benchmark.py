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


@pytest.fixture
def runner(state, audit, registry):
    envelope = IsolationEnvelope(state, backend="namespace")
    return BenchmarkRunner(state, audit, envelope, registry)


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


def test_artifact_checker_ground_truth(tmp_path):
    check = artifact_equals("out.txt", "PASS")
    assert check(tmp_path) == (False, "missing:out.txt")
    (tmp_path / "out.txt").write_text("PASS\n")
    assert check(tmp_path) == (True, "exact-match")
    (tmp_path / "out.txt").write_text("nope")
    ok, detail = check(tmp_path)
    assert not ok and detail.startswith("content-mismatch")


def test_benchmark_records_failures_and_passes(runner, state, registry):
    seed_fresh_security_evidence(registry, fingerprint_for(MockAgentAdapter(), "net-allow;tmpfs-private"))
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
    seed_fresh_security_evidence(registry, fingerprint_for(MockAgentAdapter(), "net-allow;tmpfs-private"))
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
