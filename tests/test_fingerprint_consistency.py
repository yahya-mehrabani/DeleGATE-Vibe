"""H-04/H-08 — Fingerprint isolation fields derive from the effective envelope."""

from __future__ import annotations

import inspect
from pathlib import Path

import pytest

from delegate.adapters import MockAgentAdapter
from delegate.benchmark import BenchmarkRunner
from delegate.diagnostics import EvidenceRegistry
from delegate.fingerprint import canonical_fingerprint
from delegate.isolation import IsolationEnvelope, isolation_fingerprint_fields
from delegate.orchestrator import fingerprint_for
from delegate.policy import PolicyService


def _envelope(state, network):
    return IsolationEnvelope(state, backend="namespace", network=network)


def test_h04_identical_envelopes_identical_fingerprints(state):
    adapter = MockAgentAdapter()
    assert fingerprint_for(adapter, _envelope(state, "deny")) == fingerprint_for(
        adapter, _envelope(state, "deny")
    )


def test_h04_net_deny_and_net_allow_are_distinct_identities(state):
    adapter = MockAgentAdapter()
    deny = fingerprint_for(adapter, _envelope(state, "deny"))
    allow = fingerprint_for(adapter, _envelope(state, "allow"))
    assert deny != allow


def test_h04_isolation_fields_derived_from_envelope(state):
    assert isolation_fingerprint_fields(_envelope(state, "deny")) == {
        "isolation_backend": "namespace",
        "isolation_policy": "net-deny;tmpfs-private",
    }
    assert isolation_fingerprint_fields(_envelope(state, "allow")) == {
        "isolation_backend": "namespace",
        "isolation_policy": "net-allow;tmpfs-private",
    }


def test_h04_caller_cannot_declare_isolation_policy(state):
    params = inspect.signature(fingerprint_for).parameters
    assert "isolation_policy" not in params
    source = inspect.getsource(fingerprint_for)
    assert "net-deny;tmpfs-private" not in source
    assert "net-allow;tmpfs-private" not in source


def test_h04_orchestrator_and_benchmark_share_derivation(state, audit):
    import delegate.benchmark as benchmark_module

    source = inspect.getsource(benchmark_module)
    assert 'fingerprint_for(adapter, self.envelope)' in source
    assert '"net-allow;tmpfs-private"' not in source

    envelope = _envelope(state, "allow")
    registry = EvidenceRegistry(state)
    runner = BenchmarkRunner(state, audit, envelope, registry)
    adapter = MockAgentAdapter()
    assert fingerprint_for(adapter, runner.envelope) == fingerprint_for(adapter, envelope)
    assert fingerprint_for(adapter, runner.envelope) != fingerprint_for(
        adapter, _envelope(state, "deny")
    )


def test_h04_evidence_for_one_configuration_cannot_authorize_the_other(state):
    from conftest import make_evidence, make_verification
    from delegate.events import PolicyDenied

    adapter = MockAgentAdapter()
    fp_deny = fingerprint_for(adapter, _envelope(state, "deny"))
    fp_allow = fingerprint_for(adapter, _envelope(state, "allow"))
    verification = make_verification(isolation_id="iso-fp4")
    policy = PolicyService()
    with pytest.raises(PolicyDenied):
        policy.evaluate_dispatch(
            attempt="a", fingerprint=fp_deny,
            verification=verification,
            evidence=make_evidence(fp_allow, verification),
            deadline_s=60,
        )


def test_h08_unknown_fields_are_honest(state):
    import platform

    source = inspect.getsource(fingerprint_for)
    assert '"permission_policy": "unknown"' in source
    assert '"extensions_loaded": "unknown"' in source
    assert '"external-envelope"' not in source
    fields = {
        "agent": "mock-agent", "agent_version": "1.0.0", "agent_digest": "unknown",
        "model_requested": "default", "model_resolved": "unknown", "effort": "unknown",
        "invocation_mode": "headless", "permission_policy": "unknown",
        **isolation_fingerprint_fields(_envelope(state, "deny")),
        "runtime_version": platform.python_version(),
        "os": platform.system(), "kernel": platform.release(),
        "extensions_loaded": "unknown", "auth_method_class": "none",
    }
    assert canonical_fingerprint(fields) == fingerprint_for(
        MockAgentAdapter(), _envelope(state, "deny")
    )
