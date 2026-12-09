"""Run the Phase 6 mini-benchmark against a real agent CLI (default: opencode).

Usage: python3 scripts/run_benchmark_opencode.py [state_dir]

No security evidence is seeded here. Every trial independently follows the full
trust chain: fresh isolation instance -> verification -> instance-bound evidence
registration -> policy authorization -> worker spawn. The fingerprint-level
pre-filter is disabled for this script because it is redundant with per-trial
gating and only a manually seeded record could ever satisfy it. The report is
written to <state_dir>/benchmark-report.json and printed. n is small by design;
no significance claims are made.

WARNING: benchmark trials run a real agent under a network-allow envelope with
host-wide egress. DeleGATE does not confine the filesystem outside the private
/tmp mount and does not enforce OpenCode tool/MCP/plugin permissions. Run this
only in a disposable or otherwise approved environment.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from delegate.adapters_opencode import OpenCodeAdapter  # noqa: E402
from delegate.audit import AuditLog  # noqa: E402
from delegate.benchmark import (  # noqa: E402
    BenchmarkRunner,
    BenchmarkTask,
    artifact_equals,
    write_report,
)
from delegate.diagnostics import EvidenceRegistry  # noqa: E402
from delegate.isolation import IsolationEnvelope  # noqa: E402

TASKS = [
    BenchmarkTask(
        id="file-exact", category="implementation",
        prompt="Create a file named bench_pass.txt in the current directory "
               "containing exactly the single word PASS (no other text).",
        checker=artifact_equals("bench_pass.txt", "PASS"),
        deadline_s=180,
    ),
    BenchmarkTask(
        id="compute-sum", category="implementation",
        prompt="Compute 17 + 25 and create a file named bench_sum.txt in the "
               "current directory containing exactly the decimal result.",
        checker=artifact_equals("bench_sum.txt", "42"),
        deadline_s=180,
    ),
]


def main() -> int:
    state_dir = (
        Path(sys.argv[1]) if len(sys.argv) > 1
        else Path.home() / ".cache" / "delegate-benchmark"
    )
    state_dir.mkdir(parents=True, exist_ok=True)

    adapter = OpenCodeAdapter()
    if not adapter.available:
        raise SystemExit("opencode binary not found")

    envelope = IsolationEnvelope(state_dir, backend="namespace", network="allow")
    verified = envelope.verified_instance()
    if not verified.verified:
        raise SystemExit(f"isolation verification failed: {verified.canaries}")

    registry = EvidenceRegistry(state_dir)

    audit = AuditLog(state_dir / "audit.jsonl")
    runner = BenchmarkRunner(state_dir, audit, envelope, registry, suite_version="bench-v1")
    report = runner.run(
        {"opencode": adapter},
        TASKS,
        trials_per_task=2,
        require_fresh_security_evidence=False,
    )
    out = state_dir / "benchmark-report.json"
    write_report(report, out)
    print(json.dumps(report.to_dict(), indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
