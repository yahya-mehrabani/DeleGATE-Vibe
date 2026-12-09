"""H-01 — Policy budget accounting is thread-safe under concurrent dispatch."""

from __future__ import annotations

import threading

import pytest

from conftest import make_evidence, make_verification
from delegate.events import PolicyDenied
from delegate.fingerprint import canonical_fingerprint
from delegate.policy import PolicyService

FP = canonical_fingerprint({
    "agent": "mock-agent", "agent_version": "1.0.0", "agent_digest": "unknown",
    "model_requested": "default", "model_resolved": "unknown", "effort": "unknown",
    "invocation_mode": "headless", "permission_policy": "unknown",
    "isolation_backend": "namespace", "isolation_policy": "net-deny;tmpfs-private",
    "runtime_version": "3.12.0", "os": "Linux", "kernel": "6.1.0",
    "extensions_loaded": "unknown", "auth_method_class": "none",
})

ROUNDS = 5
THREADS = 32


def _allowed_kwargs(attempt: str):
    verification = make_verification(isolation_id="iso-h01")
    return dict(
        attempt=attempt,
        fingerprint=FP,
        verification=verification,
        evidence=make_evidence(FP, verification),
        deadline_s=60,
    )


def test_h01_concurrent_dispatch_never_exceeds_max_workers():
    for round_no in range(ROUNDS):
        policy = PolicyService(max_workers=4)
        barrier = threading.Barrier(THREADS)
        results: dict[str, str] = {}
        lock = threading.Lock()
        peak = {"value": 0}

        def worker(i: int) -> None:
            barrier.wait()
            try:
                policy.evaluate_dispatch(**_allowed_kwargs(f"attempt-{round_no}-{i}"))
                outcome = "allowed"
            except PolicyDenied as exc:
                outcome = exc.reason_code or "denied"
            with lock:
                results[f"attempt-{round_no}-{i}"] = outcome
                active = len(policy.active_workers)
                if active > peak["value"]:
                    peak["value"] = active

        threads = [threading.Thread(target=worker, args=(i,)) for i in range(THREADS)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()

        allowed = [a for a, o in results.items() if o == "allowed"]
        denied = [a for a, o in results.items() if o == "E_BUDGET_EXCEEDED"]
        assert len(allowed) == 4
        assert len(denied) == THREADS - 4
        assert peak["value"] <= 4
        assert sorted(allowed) == sorted(policy.active_workers)
        assert all(a not in denied for a in policy.active_workers)

        for attempt in allowed:
            policy.release(attempt)
        assert policy.active_workers == []


def test_h01_concurrent_releases_do_not_corrupt_accounting():
    policy = PolicyService(max_workers=THREADS)
    barrier = threading.Barrier(THREADS)
    for i in range(THREADS):
        policy.evaluate_dispatch(**_allowed_kwargs(f"rel-{i}"))
    assert len(policy.active_workers) == THREADS

    def releaser(i: int) -> None:
        barrier.wait()
        for _ in range(3):
            policy.release(f"rel-{i}")

    threads = [threading.Thread(target=releaser, args=(i,)) for i in range(THREADS)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert policy.active_workers == []


def test_h01_denied_dispatch_never_acquires_slot():
    policy = PolicyService(max_workers=1)
    policy.evaluate_dispatch(**_allowed_kwargs("holder"))
    with pytest.raises(PolicyDenied) as err:
        policy.evaluate_dispatch(**_allowed_kwargs("excess"))
    assert err.value.reason_code == "E_BUDGET_EXCEEDED"
    assert policy.active_workers == ["holder"]


def test_h01_duplicate_attempt_is_rejected_not_double_counted():
    policy = PolicyService(max_workers=4)
    policy.evaluate_dispatch(**_allowed_kwargs("dup"))
    with pytest.raises(ValueError):
        policy.evaluate_dispatch(**_allowed_kwargs("dup"))
    assert policy.active_workers == ["dup"]


def test_h01_existing_denial_semantics_unchanged():
    policy = PolicyService()
    with pytest.raises(PolicyDenied) as err:
        policy.evaluate_dispatch(**_allowed_kwargs("a1") | {"verification": None})
    assert err.value.reason_code == "E_ISOLATION_UNVERIFIED"
    assert policy.active_workers == []
