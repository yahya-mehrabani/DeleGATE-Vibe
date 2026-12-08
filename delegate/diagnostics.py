"""Phase 4 — diagnostics engine, capability profiles, and evidence registry.

Each probe is a bounded, deterministic operation executed inside a verified isolation
instance. Evidence levels follow the charter: probes produce ``Observed`` records;
everything not probed stays ``Unknown``. Profiles are keyed by configuration
fingerprint; security evidence and quality evidence are stored separately and a
fresh quality result never refreshes stale security evidence.
"""

from __future__ import annotations

import json
import subprocess
import time
import uuid
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Callable

from .adapters import AgentAdapter
from .fingerprint import canonical_fingerprint
from .isolation import IsolationEnvelope, IsolationFailed
from .supervisor import WorkerSupervisor

EVIDENCE_LEVELS = ("Verified", "Observed", "Declared", "Inferred", "Unknown", "Contradicted")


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
    """Append-only registry; superseded records keep provenance, never overwritten."""

    def __init__(self, state_dir: Path):
        self.path = Path(state_dir) / "evidence" / "registry.jsonl"
        self.path.parent.mkdir(parents=True, exist_ok=True)

    def record(self, rec: EvidenceRecord) -> None:
        with self.path.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(rec.to_dict(), sort_keys=True, default=str) + "\n")

    def latest(self, fingerprint: str, dimension: str) -> EvidenceRecord | None:
        if not self.path.exists():
            return None
        found = None
        for line in self.path.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            rec = json.loads(line)
            if rec["fingerprint"] == fingerprint and rec["dimension"] == dimension:
                found = EvidenceRecord(**rec)
        return found

    def security_evidence_fresh(self, fingerprint: str, max_age_s: int = 86400) -> bool:
        rec = self.latest(fingerprint, "security.isolation_verified")
        if rec is None or rec.result is not True:
            return False
        ts = time.mktime(time.strptime(rec.timestamp, "%Y-%m-%dT%H:%M:%SZ"))
        return (time.time() - ts) <= max_age_s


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
