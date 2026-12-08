"""Deterministic policy service (C-003). No LLM, worker, or selector may override it."""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from typing import Any, Optional

from .events import PolicyDenied

MAX_DEADLINE_S = 3600
DENY_REASONS = {
    "E_ISOLATION_UNVERIFIED": "unattended dispatch requires a VERIFIED isolation instance",
    "E_STALE_SECURITY_EVIDENCE": "security evidence is missing, stale, or fingerprint-mismatched",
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

    Network egress is denied unless explicitly permitted for this policy instance
    (ADR-0004); even then the isolation profile must be canary-verified for egress.
    """

    def __init__(
        self,
        max_workers: int = 4,
        active_workers: Optional[list[str]] = None,
        network_permitted: bool = False,
    ):
        self.max_workers = max_workers
        self.active_workers: list[str] = active_workers if active_workers is not None else []
        self.network_permitted = network_permitted
        self.decisions: list[PolicyDecision] = []

    def _digest(self, request: dict[str, Any]) -> str:
        canonical = json.dumps(request, sort_keys=True, separators=(",", ":"))
        return "sha256:" + hashlib.sha256(canonical.encode()).hexdigest()[:16]

    def evaluate_dispatch(
        self,
        attempt: str,
        fingerprint: Optional[str],
        isolation_state: Optional[str],
        deadline_s: int,
        wants_network: bool = False,
        security_evidence_fresh: bool = False,
    ) -> PolicyDecision:
        request = {
            "kind": "dispatch",
            "attempt": attempt,
            "fingerprint": fingerprint,
            "isolation_state": isolation_state,
            "deadline_s": deadline_s,
            "network": wants_network,
            "security_evidence_fresh": security_evidence_fresh,
        }
        digest = self._digest(request)
        reasons: list[str] = []
        code: Optional[str] = None

        if not fingerprint:
            code, reasons = "E_NO_FINGERPRINT", [DENY_REASONS["E_NO_FINGERPRINT"]]
        elif not isolation_state or isolation_state != "VERIFIED":
            code, reasons = "E_ISOLATION_UNVERIFIED", [
                DENY_REASONS["E_ISOLATION_UNVERIFIED"]
            ]
        elif not security_evidence_fresh:
            code, reasons = "E_STALE_SECURITY_EVIDENCE", [
                DENY_REASONS["E_STALE_SECURITY_EVIDENCE"]
            ]
        elif deadline_s <= 0 or deadline_s > MAX_DEADLINE_S:
            code, reasons = "E_INVALID_DEADLINE", [DENY_REASONS["E_INVALID_DEADLINE"]]
        elif len(self.active_workers) >= self.max_workers:
            code, reasons = "E_BUDGET_EXCEEDED", [DENY_REASONS["E_BUDGET_EXCEEDED"]]
        elif wants_network and not self.network_permitted:
            code, reasons = "E_NETWORK_NOT_PERMITTED", [
                DENY_REASONS["E_NETWORK_NOT_PERMITTED"]
            ]

        decision = PolicyDecision(
            request_digest=digest,
            allow=code is None,
            reason_code=code,
            reasons=reasons,
        )
        self.decisions.append(decision)
        if not decision.allow:
            raise PolicyDenied(decision.reason_code, decision.reasons)
        self.active_workers.append(attempt)
        return decision

    def release(self, attempt: str) -> None:
        if attempt in self.active_workers:
            self.active_workers.remove(attempt)
