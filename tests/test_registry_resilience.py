"""H-06/H-07 — Resilient evidence registry reads; no seeded benchmark evidence."""

from __future__ import annotations

import inspect
import json
import time

import pytest

from conftest import make_evidence, make_verification
from delegate.adapters import MockAgentAdapter
from delegate.diagnostics import (
    EvidenceRecord,
    EvidenceRegistry,
    security_evidence_from_verification,
)
from delegate.events import PolicyDenied
from delegate.fingerprint import canonical_fingerprint
from delegate.isolation import IsolationEnvelope
from delegate.policy import PolicyService

FP = canonical_fingerprint({
    "agent": "mock-agent", "agent_version": "1.0.0", "agent_digest": "unknown",
    "model_requested": "default", "model_resolved": "unknown", "effort": "unknown",
    "invocation_mode": "headless", "permission_policy": "unknown",
    "isolation_backend": "namespace", "isolation_policy": "net-deny;tmpfs-private",
    "runtime_version": "3.12.0", "os": "Linux", "kernel": "6.1.0",
    "extensions_loaded": "unknown", "auth_method_class": "none",
})


def _valid_record(isolation_id="iso-good", result=True, **extra):
    rec = security_evidence_from_verification(
        FP, make_verification(isolation_id=isolation_id)
    )
    if not result:
        rec.result = False
        rec.level = "Contradicted"
    for key, value in extra.items():
        setattr(rec, key, value) if hasattr(rec, key) else None
    return rec


def _write_lines(registry: EvidenceRegistry, lines: list[str]) -> None:
    registry.path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def _line(rec: EvidenceRecord, extra_fields: dict | None = None) -> str:
    data = rec.to_dict()
    if extra_fields:
        data.update(extra_fields)
    return json.dumps(data, sort_keys=True, default=str)


def test_h07_valid_records_retrievable_around_corruption(state):
    registry = EvidenceRegistry(state)
    good = _valid_record(isolation_id="iso-good")
    _write_lines(registry, [
        _line(good),
        "{not valid json",
        "",
        json.dumps(["a", "list"]),
        json.dumps("a scalar"),
        json.dumps({"dimension": "security.isolation_verified"}),
        _line(_valid_record(isolation_id="iso-later"), {"unknown_future": {"x": 1}}),
        "{also broken",
    ])
    found = registry.security_evidence_for(FP, "iso-good")
    assert found is not None and found.isolation_id == "iso-good"
    assert registry.malformed_records >= 4
    assert registry.security_evidence_for(FP, "iso-later") is not None


def test_h07_malformed_lines_do_not_crash_latest(state):
    registry = EvidenceRegistry(state)
    quality = EvidenceRecord(
        fingerprint=FP, dimension="quality.x", level="Observed", scope="s",
        procedure="p", result=True,
        timestamp=time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        environment="e",
    )
    _write_lines(registry, ["{{{", _line(quality), "null"])
    assert registry.latest(FP, "quality.x") is not None
    assert registry.latest(FP, "absent") is None


def test_h07_invalid_types_and_levels_never_authorize(state):
    registry = EvidenceRegistry(state)
    good = _valid_record(isolation_id="iso-t")
    bad_type = _line(good).replace('"result": true', '"result": "true"')
    bad_level = _line(_valid_record(isolation_id="iso-l")).replace(
        '"Verified"', '"TotallyVerified"'
    )
    _write_lines(registry, [bad_type, bad_level])
    assert registry.security_evidence_for(FP, "iso-t") is None
    assert registry.security_evidence_for(FP, "iso-l") is None


def test_h07_failed_and_legacy_records_never_authorize(state):
    registry = EvidenceRegistry(state)
    failed = _valid_record(isolation_id="iso-f", result=False)
    legacy = _valid_record(isolation_id="iso-legacy")
    legacy.isolation_id = None
    _write_lines(registry, [_line(failed), _line(legacy)])
    assert registry.security_evidence_for(FP, "iso-f") is None
    assert registry.security_evidence_for(FP, "iso-legacy") is None
    assert registry.security_evidence_fresh(FP) is False


def test_h07_unknown_fields_cannot_alter_recognized_fields(state):
    registry = EvidenceRegistry(state)
    claimed = _valid_record(isolation_id="iso-claim", result=False)
    _write_lines(registry, [
        _line(claimed, {"result_override": True, "force_allow": "yes"}),
    ])
    assert registry.security_evidence_for(FP, "iso-claim") is None
    parsed = registry.malformed_records
    registry2 = EvidenceRegistry(state)
    assert registry2.malformed_records == 0


def test_h07_corruption_counter_observables_without_raw_content(state):
    registry = EvidenceRegistry(state)
    raw = '{"fingerprint": "' + FP + '", "token": "SYNTH-SECRET-CANARY"'
    _write_lines(registry, [raw])
    registry.security_evidence_fresh(FP)
    assert isinstance(registry.malformed_records, int)
    assert registry.malformed_records == 1


def test_h07_policy_still_denies_legacy_unscoped_evidence():
    policy = PolicyService()
    verification = make_verification(isolation_id="iso-now")
    legacy = make_evidence(FP, verification)
    legacy.isolation_id = None
    with pytest.raises(PolicyDenied) as err:
        policy.evaluate_dispatch(
            attempt="a", fingerprint=FP, verification=verification,
            evidence=legacy, deadline_s=60,
        )
    assert err.value.reason_code == "E_EVIDENCE_MISMATCH"


def test_h06_benchmark_script_seeds_no_evidence():
    import pathlib

    script = (
        pathlib.Path(__file__).resolve().parents[1]
        / "scripts" / "run_benchmark_opencode.py"
    )
    source = script.read_text(encoding="utf-8")
    assert "EvidenceRecord(" not in source
    assert "security.isolation_verified" not in source
    assert "require_fresh_security_evidence=False" in source


def test_h06_legacy_record_alone_cannot_start_a_trial(state, audit):
    registry = EvidenceRegistry(state)
    legacy = _valid_record(isolation_id="iso-legacy")
    legacy.isolation_id = None
    registry.record(legacy)
    policy = PolicyService(max_workers=4, network_permitted=True)

    class Counting(PolicyService):
        def __init__(self, **kwargs):
            super().__init__(**kwargs)
            self.evaluated = 0

        def evaluate_dispatch(self, **kwargs):
            self.evaluated += 1
            return super().evaluate_dispatch(**kwargs)

    counting = Counting(max_workers=4, network_permitted=True)
    from delegate.benchmark import BenchmarkRunner, BenchmarkTask, artifact_equals

    runner = BenchmarkRunner(
        state, audit, IsolationEnvelope(state, backend="container", network="allow"),
        registry, policy=counting,
    )
    task = BenchmarkTask(
        id="t", category="implementation", prompt="p",
        checker=artifact_equals("artifact.txt", "done"), deadline_s=60,
    )
    report = runner.run(
        {"mock-agent": MockAgentAdapter(mode="success")}, [task], trials_per_task=1,
        require_fresh_security_evidence=False,
    )
    assert report.records[0].outcome == "blocked"
    assert report.records[0].checker_detail == "isolation_verification_failed"
    assert counting.evaluated == 0
    assert counting.active_workers == []
