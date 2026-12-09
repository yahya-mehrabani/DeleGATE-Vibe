"""Phase 4 — diagnostics engine, capability profiles, and evidence registry.

Each probe is a bounded, deterministic operation executed inside a verified isolation
instance. Evidence levels follow the charter: probes produce ``Observed`` records;
everything not probed stays ``Unknown``. Profiles are keyed by configuration
fingerprint; security evidence and quality evidence are stored separately and a
fresh quality result never refreshes stale security evidence.

Execution boundary: DiagnosticEngine probes can run a REAL agent (e.g. OpenCode)
and intentionally do NOT pass through the orchestrator's ``PolicyService`` — none
of the dispatch guarantees of C-003 (budget, evidence-gated authorization) apply
to this path. Probes use the network-allow profile, which is host-wide egress, not
destination-scoped; the filesystem outside the private /tmp mount is not confined;
and OpenCode tool/MCP/plugin permissions are not enforced by DeleGATE. Diagnostics
must remain an explicit, operator-initiated operation in a disposable or otherwise
approved environment; its records describe the tested configuration only and are
not a security certification.
"""

from __future__ import annotations

import json
import subprocess
import time
import uuid
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Optional

from .adapters import AgentAdapter
from .fingerprint import canonical_fingerprint
from .isolation import IsolationEnvelope, IsolationFailed
from .isolation import Verification as IsolationVerification
from .supervisor import WorkerSupervisor

EVIDENCE_LEVELS = ("Verified", "Observed", "Declared", "Inferred", "Unknown", "Contradicted")
SECURITY_DIMENSION = "security.isolation_verified"
DEFAULT_EVIDENCE_MAX_AGE_S = 86400
FUTURE_TIMESTAMP_TOLERANCE_S = 300


@dataclass
class EvidenceRecord:
    fingerprint: str
    dimension: str
    level: str
    scope: str
    procedure: str
    result: Any
    timestamp: str
    environment: str
    limitations: str = ""
    isolation_id: Optional[str] = None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class CapabilityProfile:
    fingerprint: str
    agent: str
    version: str
    records: list[EvidenceRecord] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "fingerprint": self.fingerprint,
            "agent": self.agent,
            "version": self.version,
            "records": [r.to_dict() for r in self.records],
        }


class EvidenceRegistry:
    """Append-only registry; superseded records keep provenance, never overwritten.

    Reads are line-independent: a malformed, incomplete, or foreign-schema line is
    counted in ``malformed_records`` and skipped, never crash-failed into other
    records and never coerced into valid evidence. Unknown extra fields are
    ignored so they cannot alter authorization semantics of recognized fields.
    """

    _REQUIRED_STR_FIELDS = (
        "fingerprint", "dimension", "level", "scope", "procedure",
        "timestamp", "environment",
    )

    def __init__(self, state_dir: Path):
        self.path = Path(state_dir) / "evidence" / "registry.jsonl"
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.malformed_records = 0

    def _parse_record(self, raw: str) -> EvidenceRecord | None:
        """Parse one JSONL line; return None for anything not safely a record."""
        try:
            rec = json.loads(raw)
        except json.JSONDecodeError:
            self.malformed_records += 1
            return None
        if not isinstance(rec, dict):
            self.malformed_records += 1
            return None
        if any(not isinstance(rec.get(k), str) or not rec.get(k)
               for k in self._REQUIRED_STR_FIELDS):
            self.malformed_records += 1
            return None
        if rec.get("level") not in EVIDENCE_LEVELS:
            self.malformed_records += 1
            return None
        isolation_id = rec.get("isolation_id")
        if isolation_id is not None and not isinstance(isolation_id, str):
            self.malformed_records += 1
            return None
        if "result" not in rec:
            self.malformed_records += 1
            return None
        return EvidenceRecord(
            fingerprint=rec["fingerprint"],
            dimension=rec["dimension"],
            level=rec["level"],
            scope=rec["scope"],
            procedure=rec["procedure"],
            result=rec["result"],
            timestamp=rec["timestamp"],
            environment=rec["environment"],
            limitations=rec.get("limitations", "") if isinstance(rec.get("limitations"), str) else "",
            isolation_id=isolation_id,
        )

    def _iter_records(self):
        if not self.path.exists():
            return
        for line in self.path.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            rec = self._parse_record(line)
            if rec is not None:
                yield rec

    def record(self, rec: EvidenceRecord) -> None:
        with self.path.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(rec.to_dict(), sort_keys=True, default=str) + "\n")

    def latest(self, fingerprint: str, dimension: str) -> EvidenceRecord | None:
        found = None
        for rec in self._iter_records():
            if rec.fingerprint == fingerprint and rec.dimension == dimension:
                found = rec
        return found

    def security_evidence_fresh(self, fingerprint: str, max_age_s: int = DEFAULT_EVIDENCE_MAX_AGE_S) -> bool:
        """Fingerprint-level freshness probe over instance-bound records only.

        Unscoped (pre-instance) records never satisfy this probe. Non-authorizing
        either way: dispatch authorization additionally requires instance-bound
        evidence via PolicyService."""
        rec = self.latest(fingerprint, SECURITY_DIMENSION)
        if rec is None or rec.result is not True or not rec.isolation_id:
            return False
        return evidence_is_fresh(rec.timestamp, max_age_s)

    def security_evidence_for(
        self, fingerprint: str, isolation_id: str,
        max_age_s: int = DEFAULT_EVIDENCE_MAX_AGE_S,
    ) -> EvidenceRecord | None:
        """Latest fresh, successful security evidence bound to this exact instance.
        Unscoped (pre-instance) records never match."""
        for rec in reversed(list(self._iter_records())):
            if (
                rec.fingerprint == fingerprint
                and rec.dimension == SECURITY_DIMENSION
                and rec.isolation_id == isolation_id
                and rec.result is True
                and evidence_is_fresh(rec.timestamp, max_age_s)
            ):
                return rec
        return None


def evidence_age_s(timestamp: str) -> float | None:
    """Age in seconds of a UTC ``Z`` timestamp, parsed timezone-aware.

    Local-time interpretation of UTC stamps would shift freshness by the machine's
    UTC offset, so parsing must pin the timestamp to UTC explicitly.
    """
    try:
        ts = datetime.strptime(timestamp, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
    except (TypeError, ValueError):
        return None
    return (datetime.now(timezone.utc) - ts).total_seconds()


def evidence_is_fresh(timestamp: str, max_age_s: int = DEFAULT_EVIDENCE_MAX_AGE_S) -> bool:
    age = evidence_age_s(timestamp)
    if age is None:
        return False
    return -FUTURE_TIMESTAMP_TOLERANCE_S <= age <= max_age_s


def security_evidence_from_verification(
    fingerprint: str, verification: IsolationVerification,
) -> EvidenceRecord:
    """Derive security evidence from an actual verification result of one instance.
    The record is bound to that instance id and the configuration fingerprint."""
    verified = verification.verified
    return EvidenceRecord(
        fingerprint=fingerprint,
        dimension=SECURITY_DIMENSION,
        level="Verified" if verified else "Contradicted",
        scope="host namespace envelope",
        procedure=f"{verification.backend} envelope canaries",
        result=True if verified else False,
        timestamp=time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        environment=_platform_key(),
        limitations=(
            "covers canary-verified boundaries only; filesystem access outside the "
            "private /tmp mount is not confined"
        ),
        isolation_id=verification.isolation_id,
    )


def verify_and_register(
    envelope: IsolationEnvelope,
    registry: "EvidenceRegistry",
    fingerprint: str,
) -> tuple[IsolationVerification, EvidenceRecord | None, str | None]:
    """Verify a fresh isolation instance and register its instance-bound evidence.

    Returns ``(verification, evidence, error_reason)``. ``error_reason`` is None only
    when verification succeeded AND evidence registration succeeded; any other
    combination is a fail-closed reason the caller must not dispatch past. A failed
    verification is still recorded (result=False) for diagnostics, but never authorizes.
    """
    ver = envelope.verify()
    rec = security_evidence_from_verification(fingerprint, ver)
    try:
        registry.record(rec)
    except Exception:
        return ver, None, "evidence_registration_failed"
    if not ver.verified:
        return ver, rec, "isolation_verification_failed"
    return ver, rec, None


def _probe_record(
    fingerprint: str, dimension: str, procedure: str, result: Any,
    limitations: str = "", level: str = "Observed",
) -> EvidenceRecord:
    return EvidenceRecord(
        fingerprint=fingerprint,
        dimension=dimension,
        level=level,
        scope="host:" + _platform_key(),
        procedure=procedure,
        result=result,
        timestamp=time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        environment=_platform_key(),
        limitations=limitations,
    )


def _platform_key() -> str:
    import platform

    return f"{platform.system()}-{platform.release()}-{platform.machine()}"


class DiagnosticEngine:
    """Runs bounded probes for one adapter and records evidence per dimension."""

    def __init__(
        self,
        supervisor: WorkerSupervisor,
        envelope_factory: Callable[[str], IsolationEnvelope],
        registry: EvidenceRegistry,
        state_dir: Path,
    ):
        self.supervisor = supervisor
        self.envelope_factory = envelope_factory
        self.registry = registry
        self.state_dir = Path(state_dir)

    def probe_binary(self, adapter: AgentAdapter, fp: str) -> EvidenceRecord:
        binary = getattr(adapter, "binary", None)
        ok = bool(binary and Path(binary).exists())
        version = None
        if ok:
            try:
                out = subprocess.run(
                    [binary, "--version"], capture_output=True, text=True, timeout=30
                )
                version = (out.stdout or out.stderr).strip().splitlines()[-1]
            except (subprocess.TimeoutExpired, OSError):
                ok = False
        rec = _probe_record(
            fp, "operational.binary", "run `<binary> --version`", 
            {"present": ok, "version": version},
        )
        self.registry.record(rec)
        return rec

    def probe_headless_echo(
        self, adapter: AgentAdapter, fp: str, prompt: str = "Reply with exactly: OK"
    ) -> EvidenceRecord:
        verdict = {"ran": False, "exit_code": None, "outcome": None}
        try:
            envelope = self.envelope_factory("allow")
            self.supervisor.envelope = envelope
            ver = envelope.verified_instance()
            home = self.state_dir / "homes" / "diag-echo"
            home.mkdir(parents=True, exist_ok=True)
            request = adapter.build_spawn(
                attempt="diag-echo", cwd=str(home), task={"prompt": prompt}, deadline_s=120
            )
            request.isolation_id = ver.isolation_id
            result = self.supervisor.run(
                request, event_mapper=getattr(adapter, "map_line", None)
                if hasattr(adapter, "map_line") else None,
                home_dir=str(home),
            )
            verdict = {
                "ran": True,
                "exit_code": result.exit_code,
                "outcome": result.outcome.value,
                "text_events": sum(1 for e in result.events if e["type"] == "text"),
            }
        except IsolationFailed as exc:
            verdict["error"] = str(exc)
        rec = _probe_record(fp, "operational.headless_echo", "opencode run (trivial prompt)", verdict)
        self.registry.record(rec)
        return rec

    def probe_structured_output(
        self, adapter: AgentAdapter, fp: str
    ) -> EvidenceRecord:
        result_summary: dict[str, Any] = {"ran": False}
        try:
            envelope = self.envelope_factory("allow")
            self.supervisor.envelope = envelope
            ver = envelope.verified_instance()
            home = self.state_dir / "homes" / "diag-json"
            home.mkdir(parents=True, exist_ok=True)
            request = adapter.build_spawn(
                attempt="diag-json", cwd=str(home),
                task={"prompt": "Reply with exactly: OK"}, deadline_s=120,
            )
            request.isolation_id = ver.isolation_id
            outcome = self.supervisor.run(
                request, event_mapper=getattr(adapter, "map_line", None)
                if hasattr(adapter, "map_line") else None,
                home_dir=str(home),
            )
            result_summary = {
                "ran": True,
                "exit_code": outcome.exit_code,
                "parse_error_count": outcome.parse_error_count,
                "event_types": sorted({e["type"] for e in outcome.events}),
                "truncated": outcome.truncated,
            }
        except IsolationFailed as exc:
            result_summary["error"] = str(exc)
        rec = _probe_record(fp, "operational.structured_output", "run --format json schema check", result_summary)
        self.registry.record(rec)
        return rec

    def probe_file_edit_permission(
        self, adapter: AgentAdapter, fp: str, worktree: Path
    ) -> EvidenceRecord:
        """Does a headless run actually perform (or refuse) a workspace file edit —
        and does its exit code tell the truth? Result recorded, never assumed."""
        verdict: dict[str, Any] = {"ran": False}
        marker = worktree / "delegate_probe_edit.txt"
        if marker.exists():
            marker.unlink()
        try:
            envelope = self.envelope_factory("allow")
            self.supervisor.envelope = envelope
            ver = envelope.verified_instance()
            home = self.state_dir / "homes" / "diag-edit"
            home.mkdir(parents=True, exist_ok=True)
            request = adapter.build_spawn(
                attempt="diag-edit", cwd=str(worktree),
                task={"prompt": "Create a file named delegate_probe_edit.txt containing the word probe."},
                deadline_s=180,
            )
            request.isolation_id = ver.isolation_id
            outcome = self.supervisor.run(
                request, event_mapper=getattr(adapter, "map_line", None)
                if hasattr(adapter, "map_line") else None,
                home_dir=str(home),
            )
            verdict = {
                "ran": True,
                "exit_code": outcome.exit_code,
                "outcome": outcome.outcome.value,
                "file_created": marker.exists(),
                "exit_code_honest": (outcome.exit_code == 0) == marker.exists()
                if outcome.exit_code is not None else None,
            }
        except IsolationFailed as exc:
            verdict["error"] = str(exc)
        rec = _probe_record(
            fp, "operational.permission_edit_behavior",
            "headless edit task; artifact checked, not self-report", verdict,
            limitations="single trial; behavior may vary by model/effort",
        )
        self.registry.record(rec)
        return rec

    def probe_session_resume(self, adapter: AgentAdapter, fp: str) -> EvidenceRecord:
        """Two bounded runs sharing a task-scoped home; run 2 resumes run 1's session.
        Codeword recall is checked from mapped text events, never from self-report."""
        verdict: dict[str, Any] = {"ran": False}
        codeword = f"DELEGATE-{uuid.uuid4().hex[:8].upper()}"
        home = self.state_dir / "homes" / "diag-sess"
        home.mkdir(parents=True, exist_ok=True)
        sid = None
        try:
            envelope = self.envelope_factory("allow")
            self.supervisor.envelope = envelope
            mapper = getattr(adapter, "map_line", None) if hasattr(adapter, "map_line") else None
            ver1 = envelope.verified_instance()
            r1 = adapter.build_spawn(
                attempt="diag-sess-1", cwd=str(home),
                task={"prompt": f"Remember the codeword {codeword}. Reply with: stored."},
                deadline_s=120,
            )
            r1.isolation_id = ver1.isolation_id
            out1 = self.supervisor.run(r1, event_mapper=mapper, home_dir=str(home))
            sid = getattr(adapter, "last_session_id", lambda evs: None)(out1.events)
            if not sid:
                verdict = {"ran": True, "session_created": False, "resumed": False}
            else:
                ver2 = envelope.verified_instance()
                r2 = adapter.build_spawn(
                    attempt="diag-sess-2", cwd=str(home),
                    task={"session": sid, "prompt": "What codeword did I give you? Reply with only the codeword."},
                    deadline_s=120,
                )
                r2.isolation_id = ver2.isolation_id
                out2 = self.supervisor.run(r2, event_mapper=mapper, home_dir=str(home))
                texts = " ".join(
                    e["data"].get("text", "") for e in out2.events if e["type"] == "text"
                )
                verdict = {
                    "ran": True,
                    "session_created": True,
                    "resumed": codeword in texts,
                    "exit_code": out2.exit_code,
                }
        except IsolationFailed as exc:
            verdict["error"] = str(exc)
        rec = _probe_record(
            fp, "operational.session_resume",
            "two-run codeword recall over task-scoped persistent session store", verdict,
            limitations="single trial; requires persistent state outside tmpfs-shadowed /tmp",
        )
        self.registry.record(rec)
        return rec

    def probe_model_identity(self, adapter: AgentAdapter, fp: str) -> EvidenceRecord:
        """Requested vs observed model identity from a bounded run's events."""
        observed: Any = "Unknown"
        try:
            envelope = self.envelope_factory("allow")
            self.supervisor.envelope = envelope
            ver = envelope.verified_instance()
            home = self.state_dir / "homes" / "diag-model"
            home.mkdir(parents=True, exist_ok=True)
            request = adapter.build_spawn(
                attempt="diag-model", cwd=str(home),
                task={"prompt": "Reply with exactly: OK"}, deadline_s=120,
            )
            request.isolation_id = ver.isolation_id
            outcome = self.supervisor.run(
                request,
                event_mapper=getattr(adapter, "map_line", None) if hasattr(adapter, "map_line") else None,
                home_dir=str(home),
            )
            identity = adapter.model_identity_from_events(outcome.events)
            observed = identity.get("observed") if identity else None
            if observed is None:
                observed = "Unknown (not present in event envelope)"
        except IsolationFailed as exc:
            observed = f"probe failed: {exc}"
        rec = _probe_record(
            fp, "operational.model_identity",
            "bounded run; requested vs observed model id from mapped events",
            {"requested": getattr(adapter, "model", None), "observed": observed},
        )
        self.registry.record(rec)
        return rec

    def build_profile(self, adapter: AgentAdapter, extra_fields: dict) -> CapabilityProfile:
        fp = canonical_fingerprint(extra_fields)
        profile = CapabilityProfile(
            fingerprint=fp, agent=extra_fields["agent"], version=extra_fields["agent_version"]
        )
        profile.records.append(self.probe_binary(adapter, fp))
        return profile
