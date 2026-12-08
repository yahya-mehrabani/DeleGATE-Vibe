"""Fingerprint tests: determinism, sensitivity, secret exclusion (S-10)."""

from __future__ import annotations

import pytest

from delegate.fingerprint import canonical_fingerprint, fingerprint_inputs

BASE = {
    "agent": "mock-agent",
    "agent_version": "1.0.0",
    "agent_digest": "sha256:abc",
    "model_requested": "mock-large",
    "model_resolved": "mock-large",
    "effort": "medium",
    "invocation_mode": "headless",
    "permission_policy": "deny-by-default",
    "isolation_backend": "namespace",
    "isolation_policy": "net-deny",
    "runtime_version": "cpython-3.12",
    "os": "debian-13",
    "kernel": "6.18.62",
    "extensions_loaded": [],
    "auth_method_class": "api-key",
}


def test_fingerprint_is_deterministic():
    assert canonical_fingerprint(BASE) == canonical_fingerprint(dict(BASE))


def test_fingerprint_changes_when_relevant_dimension_changes():
    changed = dict(BASE, model_resolved="mock-small")
    assert canonical_fingerprint(BASE) != canonical_fingerprint(changed)


def test_fingerprint_rejects_secret_shaped_fields():
    with pytest.raises(ValueError):
        fingerprint_inputs(dict(BASE, model_requested="sk-SYNTH-SECRET-123"))
    with pytest.raises(ValueError):
        fingerprint_inputs(dict(BASE, model_requested="bearer-token-value"))


def test_fingerprint_ignores_unknown_fields():
    extended = dict(BASE, unknown_future_field="x")
    assert canonical_fingerprint(BASE) == canonical_fingerprint(extended)
