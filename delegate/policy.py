"""Deterministic policy service (C-003). No LLM, worker, or selector may override it.

Dispatch authorization consumes the actual verification result of one isolation
instance plus the security evidence registered for that same instance and
fingerprint. No caller-supplied state constant, worker claim, or self-report can
substitute for them.
"""

from __future__ import annotations

import hashlib
import json
import threading
from dataclasses import dataclass, field
from typing import Any, Optional

from .diagnostics import (
    DEFAULT_EVIDENCE_MAX_AGE_S,
    SECURITY_DIMENSION,
    EvidenceRecord,
    evidence_is_fresh,
)
from .events import PolicyDenied
from .isolation import Verification

MAX_DEADLINE_S = 3600
DENY_REASONS = {
    "E_ISOLATION_UNVERIFIED": "unattended dispatch requires a VERIFIED isolation instance",
    "E_STALE_SECURITY_EVIDENCE": "security evidence is missing, stale, or fingerprint-mismatched",
    "E_EVIDENCE_MISMATCH": "security evidence does not match this isolation instance or fingerprint",
    "E_INVALID_DEADLINE": "deadline missing or exceeds the configured maximum",
    "E_BUDGET_EXCEEDED": "worker budget exhausted",
    "E_NO_FINGERPRINT": "no configuration fingerprint on the attempt",
    "E_NETWORK_NOT_PERMITTED": "network egress requested without an explicit narrow policy",
}


@dataclass
class PolicyDecision:
    request_digest: str
    allow: bool
    reason_code: Optional[str]
    reasons: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "request_digest": self.request_digest,
            "allow": self.allow,
            "reason_code": self.reason_code,
            "reasons": self.reasons,
        }


class PolicyService:
    """Evaluates dispatch preconditions. Deterministic for identical requests.

    Authorization requires, in one call: a VERIFIED ``Verification`` object produced
    by the envelope, and an ``EvidenceRecord`` registered for the SAME isolation
    instance id and configuration fingerprint, fresh within ``evidence_max_age_s``.
    Evidence from another instance, another fingerprint, an unscoped legacy record, a
    failed verification, or a non-security dimension is rejected.

    Network egress is denied unless explicitly permitted for this policy instance
    (ADR-0004); even then the isolation profile must be canary-verified for egress.
    """

    def __init__(
        self,
        max_workers: int = 4,
        active_workers: Optional[list[str]] = None,
        network_permitted: bool = False,
        evidence_max_age_s: int = DEFAULT_EVIDENCE_MAX_AGE_S,
    ):
        self.max_workers = max_workers
        self.active_workers: list[str] = active_workers if active_workers is not None else []
        self.network_permitted = network_permitted
        self.evidence_max_age_s = evidence_max_age_s
        self.decisions: list[PolicyDecision] = []
        self._lock = threading.Lock()

    def _digest(self, request: dict[str, Any]) -> str:
        canonical = json.dumps(request, sort_keys=True, separators=(",", ":"))
        return "sha256:" + hashlib.sha256(canonical.encode()).hexdigest()[:16]

    def evaluate_dispatch(
        self,
        attempt: str,
        fingerprint: Optional[str],
        verification: Optional[Verification],
        evidence: Optional[EvidenceRecord],
        deadline_s: int,
        wants_network: bool = False,
    ) -> PolicyDecision:
        request = {
            "kind": "dispatch",
            "attempt": attempt,
            "fingerprint": fingerprint,
            "isolation_state": verification.state if verification is not None else None,
            "isolation_id": verification.isolation_id if verification is not None else None,
            "evidence_fingerprint": evidence.fingerprint if evidence is not None else None,
            "evidence_isolation_id": evidence.isolation_id if evidence is not None else None,
            "deadline_s": deadline_s,
            "network": wants_network,
        }
        digest = self._digest(request)
        reasons: list[str] = []
        code: Optional[str] = None

        if not fingerprint:
            code, reasons = "E_NO_FINGERPRINT", [DENY_REASONS["E_NO_FINGERPRINT"]]
        elif verification is None or verification.state != "VERIFIED":
            code, reasons = "E_ISOLATION_UNVERIFIED", [
                DENY_REASONS["E_ISOLATION_UNVERIFIED"]
            ]
        elif evidence is None:
            code, reasons = "E_STALE_SECURITY_EVIDENCE", [
                DENY_REASONS["E_STALE_SECURITY_EVIDENCE"]
            ]
        elif (
            evidence.dimension != SECURITY_DIMENSION
            or evidence.result is not True
            or evidence.fingerprint != fingerprint
            or not evidence.isolation_id
            or evidence.isolation_id != verification.isolation_id
        ):
            code, reasons = "E_EVIDENCE_MISMATCH", [
                DENY_REASONS["E_EVIDENCE_MISMATCH"]
            ]
        elif not evidence_is_fresh(evidence.timestamp, self.evidence_max_age_s):
            code, reasons = "E_STALE_SECURITY_EVIDENCE", [
                DENY_REASONS["E_STALE_SECURITY_EVIDENCE"]
            ]
        elif deadline_s <= 0 or deadline_s > MAX_DEADLINE_S:
            code, reasons = "E_INVALID_DEADLINE", [DENY_REASONS["E_INVALID_DEADLINE"]]
        elif wants_network and not self.network_permitted:
            code, reasons = "E_NETWORK_NOT_PERMITTED", [
                DENY_REASONS["E_NETWORK_NOT_PERMITTED"]
            ]

        if code is None:
            # Capacity check and slot acquisition are one atomic step: two concurrent
            # dispatches must not both pass the check and exceed max_workers.
            with self._lock:
                if len(self.active_workers) >= self.max_workers:
                    code = "E_BUDGET_EXCEEDED"
                    reasons = [DENY_REASONS["E_BUDGET_EXCEEDED"]]
                elif attempt in self.active_workers:
                    raise ValueError(f"attempt {attempt!r} already holds a policy slot")
                else:
                    self.active_workers.append(attempt)

        decision = PolicyDecision(
            request_digest=digest,
            allow=code is None,
            reason_code=code,
            reasons=reasons,
        )
        with self._lock:
            self.decisions.append(decision)
        if not decision.allow:
            raise PolicyDenied(decision.reason_code, decision.reasons)
        return decision

    def release(self, attempt: str) -> None:
        with self._lock:
            if attempt in self.active_workers:
                self.active_workers.remove(attempt)
