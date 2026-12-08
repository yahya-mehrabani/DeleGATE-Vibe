"""Deterministic policy service tests: allow/deny paths, budget, determinism (S-8)."""

from __future__ import annotations

import pytest

from delegate.events import PolicyDenied
from delegate.policy import PolicyService


def test_dispatch_denied_without_isolation():
    policy = PolicyService()
    with pytest.raises(PolicyDenied) as err:
        policy.evaluate_dispatch(
            attempt="a1",
            fingerprint="cfg-x",
            isolation_state=None,
            deadline_s=60,
            security_evidence_fresh=True,
        )
    assert err.value.reason_code == "E_ISOLATION_UNVERIFIED"


def test_dispatch_denied_on_stale_security_evidence():
    policy = PolicyService()
    with pytest.raises(PolicyDenied) as err:
        policy.evaluate_dispatch(
            attempt="a1",
            fingerprint="cfg-x",
            isolation_state="VERIFIED",
            deadline_s=60,
            security_evidence_fresh=False,
        )
    assert err.value.reason_code == "E_STALE_SECURITY_EVIDENCE"


def test_dispatch_denied_without_fingerprint():
    policy = PolicyService()
    with pytest.raises(PolicyDenied) as err:
        policy.evaluate_dispatch(
            attempt="a1",
            fingerprint=None,
            isolation_state="VERIFIED",
            deadline_s=60,
            security_evidence_fresh=True,
        )
    assert err.value.reason_code == "E_NO_FINGERPRINT"


def test_dispatch_denied_on_invalid_deadline():
    policy = PolicyService()
    for deadline in (0, -5, 99999):
        with pytest.raises(PolicyDenied) as err:
            policy.evaluate_dispatch(
                attempt="a1",
                fingerprint="cfg-x",
                isolation_state="VERIFIED",
                deadline_s=deadline,
                security_evidence_fresh=True,
            )
        assert err.value.reason_code == "E_INVALID_DEADLINE"


def test_dispatch_denied_when_budget_exhausted():
    policy = PolicyService(max_workers=1)
    policy.evaluate_dispatch(
        attempt="a1",
        fingerprint="cfg-x",
        isolation_state="VERIFIED",
        deadline_s=60,
        security_evidence_fresh=True,
    )
    with pytest.raises(PolicyDenied) as err:
        policy.evaluate_dispatch(
            attempt="a2",
            fingerprint="cfg-x",
            isolation_state="VERIFIED",
            deadline_s=60,
            security_evidence_fresh=True,
        )
    assert err.value.reason_code == "E_BUDGET_EXCEEDED"
    policy.release("a1")
    decision = policy.evaluate_dispatch(
        attempt="a2",
        fingerprint="cfg-x",
        isolation_state="VERIFIED",
        deadline_s=60,
        security_evidence_fresh=True,
    )
    assert decision.allow


def test_dispatch_denied_when_network_requested():
    policy = PolicyService()
    with pytest.raises(PolicyDenied) as err:
        policy.evaluate_dispatch(
            attempt="a1",
            fingerprint="cfg-x",
            isolation_state="VERIFIED",
            deadline_s=60,
            wants_network=True,
            security_evidence_fresh=True,
        )
    assert err.value.reason_code == "E_NETWORK_NOT_PERMITTED"


def test_allow_path_records_decision_and_slot():
    policy = PolicyService()
    decision = policy.evaluate_dispatch(
        attempt="a1",
        fingerprint="cfg-x",
        isolation_state="VERIFIED",
        deadline_s=60,
        security_evidence_fresh=True,
    )
    assert decision.allow and decision.reason_code is None
    assert "a1" in policy.active_workers
    assert len(policy.decisions) == 1
    assert policy.decisions[0].request_digest.startswith("sha256:")


def test_decisions_are_deterministic_for_identical_requests():
    p1, p2 = PolicyService(), PolicyService()
    kwargs = dict(
        attempt="a1",
        fingerprint="cfg-x",
        isolation_state="VERIFIED",
        deadline_s=60,
        security_evidence_fresh=True,
    )
    d1 = p1.evaluate_dispatch(**kwargs)
    d2 = p2.evaluate_dispatch(**kwargs)
    assert d1.request_digest == d2.request_digest
