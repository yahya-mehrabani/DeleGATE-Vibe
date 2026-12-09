"""Run the Phase 4 diagnostic suite against an installed agent CLI.

Usage: python3 scripts/run_diagnostics.py opencode [state_dir]

Every probe runs inside a verified isolation instance with its own deadline and
records an Observed-level evidence record. The JSON report is secret-free by
construction (fingerprint fields are validated; prompts are synthetic).

SECURITY BOUNDARY: diagnostics execute a real agent and do NOT pass through the
orchestrator's PolicyService — no dispatch budget or evidence-gated authorization
applies to this path. The network-allow profile used here provides host-wide
egress (not destination-scoped); the filesystem outside the private /tmp mount is
not confined; OpenCode tool/MCP/plugin permissions are not enforced by DeleGATE.
Run this only explicitly, as the operator, in a disposable or otherwise approved
environment. Results describe the tested configuration, not a security
certification.
"""

from __future__ import annotations

import json
import platform
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from delegate.adapters_opencode import OpenCodeAdapter  # noqa: E402
from delegate.audit import AuditLog  # noqa: E402
from delegate.diagnostics import DiagnosticEngine, EvidenceRegistry  # noqa: E402
from delegate.fingerprint import canonical_fingerprint  # noqa: E402
from delegate.isolation import IsolationEnvelope  # noqa: E402
from delegate.supervisor import WorkerSupervisor  # noqa: E402


def main() -> int:
    agent_id = sys.argv[1] if len(sys.argv) > 1 else "opencode"
    state_dir = (
        Path(sys.argv[2]) if len(sys.argv) > 2
        else Path.home() / ".cache" / "delegate-diagnostics"
    )
    state_dir.mkdir(parents=True, exist_ok=True)

    if agent_id != "opencode":
        raise SystemExit(f"no runner for agent {agent_id!r}")
    adapter = OpenCodeAdapter()
    if not adapter.available:
        raise SystemExit("opencode binary not found")

    def factory(network: str) -> IsolationEnvelope:
        return IsolationEnvelope(state_dir, backend="namespace", network=network)

    audit = AuditLog(state_dir / "audit.jsonl")
    supervisor = WorkerSupervisor(factory("deny"), audit, state_dir, grace_s=2.0)
    registry = EvidenceRegistry(state_dir)

    fields = {
        "agent": adapter.id,
        "agent_version": adapter.capabilities.version,
        "agent_digest": "unknown",
        "model_requested": adapter.model or "default",
        "model_resolved": "unknown",
        "effort": "unknown",
        "invocation_mode": "headless-json",
        "permission_policy": "external-envelope",
        "isolation_backend": "namespace",
        "isolation_policy": "net-allow;tmpfs-private",
        "runtime_version": platform.python_version(),
        "os": platform.system(),
        "kernel": platform.release(),
        "extensions_loaded": [],
        "auth_method_class": "none",
    }
    fp = canonical_fingerprint(fields)

    engine = DiagnosticEngine(supervisor, factory, registry, state_dir)
    records = [
        engine.probe_binary(adapter, fp),
        engine.probe_headless_echo(adapter, fp),
        engine.probe_structured_output(adapter, fp),
        engine.probe_session_resume(adapter, fp),
        engine.probe_model_identity(adapter, fp),
    ]
    worktree = state_dir / "worktrees" / "diag-edit"
    worktree.mkdir(parents=True, exist_ok=True)
    records.append(engine.probe_file_edit_permission(adapter, fp, worktree))

    report = {"fingerprint": fp, "fields": fields, "records": [r.to_dict() for r in records]}
    out = state_dir / "diagnostics-report.json"
    out.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(
        "WARNING: diagnostics run a real agent without orchestrator policy gating; "
        "net-allow egress is host-wide and tool permissions are not enforced. "
        "Use a disposable environment.",
        file=sys.stderr,
    )
    print(json.dumps(report, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
