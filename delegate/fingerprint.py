"""Configuration fingerprints (C-006 precursor): canonical, deterministic, secret-free."""

from __future__ import annotations

import hashlib
import json
from typing import Any

FINGERPRINT_FIELDS = (
    "agent",
    "agent_version",
    "agent_digest",
    "model_requested",
    "model_resolved",
    "effort",
    "invocation_mode",
    "permission_policy",
    "isolation_backend",
    "isolation_policy",
    "runtime_version",
    "os",
    "kernel",
    "extensions_loaded",
    "auth_method_class",
)

_FORBIDDEN_KEY_PARTS = ("secret", "token", "password", "credential", "api_key", "apikey")


def _assert_no_secrets(fields: dict[str, Any]) -> None:
    for key, value in fields.items():
        low_key = key.lower()
        if any(part in low_key for part in _FORBIDDEN_KEY_PARTS):
            raise ValueError(f"fingerprint field {key!r} is forbidden")
        if isinstance(value, str) and any(part in value.lower() for part in _FORBIDDEN_KEY_PARTS):
            raise ValueError(f"fingerprint value for {key!r} contains forbidden metadata")


def canonical_fingerprint(fields: dict[str, Any]) -> str:
    """Deterministic sha256 over the canonical JSON of allowed fields only.

    Unknown/extra fields are ignored rather than guessed into the identity.
    """
    known = {k: fields[k] for k in FINGERPRINT_FIELDS if k in fields}
    missing = [k for k in FINGERPRINT_FIELDS if k not in fields]
    if missing:
        raise ValueError(f"fingerprint fields missing: {missing}")
    _assert_no_secrets(known)
    canonical = json.dumps(known, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
    return "cfg-" + hashlib.sha256(canonical.encode("utf-8")).hexdigest()[:24]


def fingerprint_inputs(fields: dict[str, Any]) -> dict[str, Any]:
    known = {k: fields[k] for k in FINGERPRINT_FIELDS if k in fields}
    _assert_no_secrets(known)
    return known
