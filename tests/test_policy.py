"""Deterministic policy service tests: allow/deny paths, evidence binding, budget, determinism (S-8)."""

from __future__ import annotations

import time
from datetime import datetime, timedelta, timezone

import pytest

from conftest import make_evidence, make_verification
from delegate.events import PolicyDenied
from delegate.fingerprint import canonical_fingerprint
from delegate.policy import PolicyService

FP = canonical_fingerprint({
    "agent": "mock-agent", "agent_version": "1.0.0", "agent_digest": "unknown",
    "model_requested": "default", "model_resolved": "unknown", "effort": "unknown",
    "invocation_mode": "headless", "permission_policy": "external-envelope",
    "isolation_backend": "namespace", "isolation_policy": "net-deny;tmpfs-private",
    "runtime_version": "3.12.0", "os": "Linux", "kernel": "6.1.0",
    "extensions_loaded": [], "auth_method_class": "none",
})


def _kwargs(**overrides):
    verification = make_verification(isolation_id="iso-a")
    evidence = make_evidence(FP, verification)
    base = dict(
        attempt="a1",
        fingerprint=FP,
        verification=verification,
        evidence=evidence,
        deadline_s=60,
    )
    base.update(overrides)
    return base


def test_dispatch_denied_without_isolation():
    policy = PolicyService()
    with pytest.raises(PolicyDenied) as err:
        policy.evaluate_dispatch(**_kwargs(verification=None))
    assert err.value.reason_code == "E_ISOLATION_UNVERIFIED"


def test_dispatch_denied_when_verification_failed():
    policy = PolicyService()
    with pytest.raises(PolicyDenied) as err:
        policy.evaluate_dispatch(**_kwargs(verification=make_verification(state="FAILED")))
    assert err.value.reason_code == "E_ISOLATION_UNVERIFIED"


def test_dispatch_denied_on_missing_evidence():
    policy = PolicyService()
    with pytest.raises(PolicyDenied) as err:
        policy.evaluate_dispatch(**_kwargs(evidence=None))
    assert err.value.reason_code == "E_STALE_SECURITY_EVIDENCE"


def test_dispatch_denied_on_stale_security_evidence():
    policy = PolicyService()
    verification = make_verification(isolation_id="iso-a")
    evidence = make_evidence(FP, verification)
    evidence.timestamp = (
        (datetime.now(timezone.utc) - timedelta(hours=25)).strftime("%Y-%m-%dT%H:%M:%SZ")
    )
    with pytest.raises(PolicyDenied) as err:
        policy.evaluate_dispatch(
            attempt="a1", fingerprint=FP, verification=verification,
            evidence=evidence, deadline_s=60,
        )
    assert err.value.reason_code == "E_STALE_SECURITY_EVIDENCE"


def test_dispatch_denied_on_fingerprint_mismatch():
    policy = PolicyService()
    verification = make_verification(isolation_id="iso-a")
    evidence = make_evidence("cfg-otherfingerprint000000", verification)
    with pytest.raises(PolicyDenied) as err:
        policy.evaluate_dispatch(
            attempt="a1", fingerprint=FP, verification=verification,
            evidence=evidence, deadline_s=60,
        )
    assert err.value.reason_code == "E_EVIDENCE_MISMATCH"


def test_dispatch_denied_on_instance_mismatch():
    """Evidence registered for instance A must not authorize instance B, even with
    the same fingerprint."""
    policy = PolicyService()
    verification_b = make_verification(isolation_id="iso-b")
    evidence_for_a = make_evidence(FP, make_verification(isolation_id="iso-a"))
    with pytest.raises(PolicyDenied) as err:
        policy.evaluate_dispatch(
            attempt="a1", fingerprint=FP, verification=verification_b,
            evidence=evidence_for_a, deadline_s=60,
        )
    assert err.value.reason_code == "E_EVIDENCE_MISMATCH"


def test_dispatch_denied_on_unscoped_legacy_evidence():
    """Old records without an instance binding must not authorize a new instance."""
    from delegate.diagnostics import EvidenceRecord

    policy = PolicyService()
    legacy = EvidenceRecord(
        fingerprint=FP,
        dimension="security.isolation_verified",
        level="Verified",
        scope="test",
        procedure="namespace envelope canaries",
        result=True,
        timestamp=time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        environment="test",
        isolation_id=None,
    )
    with pytest.raises(PolicyDenied) as err:
        policy.evaluate_dispatch(
            attempt="a1", fingerprint=FP,
            verification=make_verification(isolation_id="iso-a"),
            evidence=legacy, deadline_s=60,
        )
    assert err.value.reason_code == "E_EVIDENCE_MISMATCH"


def test_dispatch_denied_on_failed_evidence_result():
    policy = PolicyService()
    verification = make_verification(isolation_id="iso-a")
    failed = make_evidence(FP, make_verification(state="FAILED", isolation_id="iso-a"))
    failed.isolation_id = verification.isolation_id
    with pytest.raises(PolicyDenied) as err:
        policy.evaluate_dispatch(
            attempt="a1", fingerprint=FP, verification=verification,
            evidence=failed, deadline_s=60,
        )
    assert err.value.reason_code == "E_EVIDENCE_MISMATCH"


def test_dispatch_denied_on_non_security_dimension():
    """A quality/benchmark record can never refresh or substitute security evidence."""
    from delegate.diagnostics import EvidenceRecord

    policy = PolicyService()
    verification = make_verification(isolation_id="iso-a")
    quality = EvidenceRecord(
        fingerprint=FP,
        dimension="quality.benchmark_pass",
        level="Observed",
        scope="test",
        procedure="benchmark trial",
        result=True,
        timestamp=time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        environment="test",
        isolation_id=verification.isolation_id,
    )
    with pytest.raises(PolicyDenied) as err:
        policy.evaluate_dispatch(
            attempt="a1", fingerprint=FP, verification=verification,
            evidence=quality, deadline_s=60,
        )
    assert err.value.reason_code == "E_EVIDENCE_MISMATCH"


def test_dispatch_denied_without_fingerprint():
    policy = PolicyService()
    with pytest.raises(PolicyDenied) as err:
        policy.evaluate_dispatch(**_kwargs(fingerprint=None))
    assert err.value.reason_code == "E_NO_FINGERPRINT"


def test_dispatch_denied_on_invalid_deadline():
    policy = PolicyService()
    for deadline in (0, -5, 99999):
        with pytest.raises(PolicyDenied) as err:
            policy.evaluate_dispatch(**_kwargs(deadline_s=deadline))
        assert err.value.reason_code == "E_INVALID_DEADLINE"


def test_dispatch_denied_when_budget_exhausted():
    policy = PolicyService(max_workers=1)
    policy.evaluate_dispatch(**_kwargs())
    with pytest.raises(PolicyDenied) as err:
        policy.evaluate_dispatch(**_kwargs(attempt="a2"))
    assert err.value.reason_code == "E_BUDGET_EXCEEDED"
    policy.release("a1")
    decision = policy.evaluate_dispatch(**_kwargs(attempt="a2"))
    assert decision.allow


def test_dispatch_denied_when_network_requested():
    policy = PolicyService()
    with pytest.raises(PolicyDenied) as err:
        policy.evaluate_dispatch(**_kwargs(wants_network=True))
    assert err.value.reason_code == "E_NETWORK_NOT_PERMITTED"


def test_allow_path_records_decision_and_slot():
    policy = PolicyService()
    decision = policy.evaluate_dispatch(**_kwargs())
    assert decision.allow and decision.reason_code is None
    assert "a1" in policy.active_workers
    assert len(policy.decisions) == 1
    assert policy.decisions[0].request_digest.startswith("sha256:")


def test_decisions_are_deterministic_for_identical_requests():
    p1, p2 = PolicyService(), PolicyService()
    d1 = p1.evaluate_dispatch(**_kwargs())
    d2 = p2.evaluate_dispatch(**_kwargs())
    assert d1.request_digest == d2.request_digest


def test_evaluate_dispatch_has_no_caller_supplied_state_input():
    """The old trust bypass accepted a literal isolation_state string; the corrected
    contract only accepts an actual Verification object."""
    import inspect

    params = inspect.signature(PolicyService.evaluate_dispatch).parameters
    assert "isolation_state" not in params
    assert "security_evidence_fresh" not in params
    assert "verification" in params and "evidence" in params
