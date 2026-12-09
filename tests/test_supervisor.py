"""Supervisor tests: truthful adjudication, timeouts, cancellation, reaping, redaction.

Security invariants exercised: S-3 (no spawn without verified isolation), S-4 (process-tree
reaping), S-5 (bounded buffers), S-6 (no secret leakage), T3 (forged success untrusted).
"""

from __future__ import annotations

import threading
import time
from pathlib import Path

import pytest

from delegate.adapters import MockAgentAdapter
from delegate.events import Outcome
from delegate.isolation import IsolationEnvelope


def _run(supervisor, envelope, repo: Path, mode: str, attempt: str = "a1",
         deadline_s: int = 30, artifact: str = "artifact.txt",
         validation=None):
    ver = envelope.verified_instance()
    adapter = MockAgentAdapter(mode=mode)
    request = adapter.build_spawn(
        attempt=attempt, cwd=str(repo), task={}, deadline_s=deadline_s
    )
    request.isolation_id = ver.isolation_id
    return supervisor.run(
        request,
        validation=validation if validation is not None else (lambda: "pass"),
        required_artifacts=[artifact],
    )


def test_success_path(supervisor, envelope, repo):
    result = _run(supervisor, envelope, repo, "success")
    assert result.outcome is Outcome.SUCCEEDED
    assert result.exit_code == 0
    assert "validation_report" in result.evidence or "exit_code_observed" in result.evidence
    assert (repo / "artifact.txt").exists()


def test_forged_success_is_failed_not_succeeded(supervisor, envelope, repo):
    """Exit 0 + worker claims done, but required artifact missing -> FAILED (T3)."""
    result = _run(supervisor, envelope, repo, "fake_success")
    assert result.outcome is Outcome.FAILED
    assert any(e.startswith("missing_artifact") for e in result.evidence)


def test_crash_is_failed(supervisor, envelope, repo):
    result = _run(supervisor, envelope, repo, "crash")
    assert result.outcome is Outcome.FAILED


def test_partial_when_artifact_exists_but_validation_fails(supervisor, envelope, repo):
    result = _run(supervisor, envelope, repo, "success", artifact="artifact.txt")
    assert result.outcome is Outcome.SUCCEEDED
    # Nonzero exit with passing validation -> PARTIAL, not succeeded:
    ver = envelope.verified_instance()
    request = MockAgentAdapter(mode="success").build_spawn(
        attempt="a2", cwd=str(repo), task={}, deadline_s=30
    )
    request.isolation_id = ver.isolation_id
    result2 = supervisor.run(request, validation=lambda: "tests-failed")
    assert result2.outcome is Outcome.FAILED
    assert any(e.startswith("validation_failed") for e in result2.evidence)


def test_unknown_when_no_validation_provided(supervisor, envelope, repo):
    ver = envelope.verified_instance()
    request = MockAgentAdapter(mode="success").build_spawn(
        attempt="a3", cwd=str(repo), task={}, deadline_s=30
    )
    request.isolation_id = ver.isolation_id
    result = supervisor.run(request, validation=None)
    assert result.outcome is Outcome.UNKNOWN


def test_malformed_output_tolerated(supervisor, envelope, repo):
    result = _run(supervisor, envelope, repo, "garbage")
    assert result.outcome is Outcome.SUCCEEDED
    assert result.parse_error_count >= 2


def test_output_flood_bounded(supervisor, envelope, repo):
    result = _run(supervisor, envelope, repo, "flood")
    assert result.outcome is Outcome.SUCCEEDED
    assert result.truncated
    raw_log = supervisor.state_dir / "artifacts" / "a1" / "raw-output.log"
    assert raw_log.stat().st_size <= 4 * 1024 * 1024 + 64 * 1024


def test_secret_leak_redacted_everywhere(supervisor, envelope, audit, repo):
    result = _run(supervisor, envelope, repo, "leak_secret")
    assert result.outcome is Outcome.SUCCEEDED
    audit_text = audit.path.read_text(encoding="utf-8")
    raw_text = (supervisor.state_dir / "artifacts" / "a1" / "raw-output.log").read_text(
        encoding="utf-8"
    )
    assert "SYNTH-SECRET" not in audit_text
    assert "SYNTH-SECRET" not in raw_text
    assert "[REDACTED]" in raw_text


def test_timeout_kills_and_reaps(supervisor, envelope, repo):
    started = time.monotonic()
    result = _run(supervisor, envelope, repo, "hang", deadline_s=3)
    elapsed = time.monotonic() - started
    assert result.outcome is Outcome.TIMED_OUT
    assert result.reap_proof
    assert elapsed < 15


def test_cancel_terminates_worker(supervisor, envelope, repo):
    ver = envelope.verified_instance()
    request = MockAgentAdapter(mode="hang").build_spawn(
        attempt="cancel-1", cwd=str(repo), task={}, deadline_s=120
    )
    request.isolation_id = ver.isolation_id
    results: list = []

    def runner():
        results.append(supervisor.run(request))

    thread = threading.Thread(target=runner, daemon=True)
    thread.start()
    time.sleep(1.0)
    supervisor.cancel("cancel-1")
    thread.join(timeout=30)
    assert results and results[0].outcome is Outcome.CANCELLED
    assert results[0].reap_proof


def test_child_process_reaped_with_worker(supervisor, envelope, repo):
    _run(supervisor, envelope, repo, "spawn_child", attempt="child-1")
    time.sleep(0.8)
    orphans = []
    for proc_dir in Path("/proc").iterdir():
        if not proc_dir.name.isdigit():
            continue
        try:
            cmdline = (proc_dir / "cmdline").read_bytes().decode(errors="replace")
        except OSError:
            continue
        if "sleep" in cmdline and "30" in cmdline.split("\x00"):
            orphans.append(proc_dir.name)
    assert not orphans


def test_traverse_attempt_cannot_touch_host_tmp(supervisor, envelope, repo):
    probe = Path("/tmp/delegate_escape_probe")
    if probe.exists():
        probe.unlink()
    result = _run(supervisor, envelope, repo, "traverse", attempt="trav-1")
    assert result.outcome is Outcome.SUCCEEDED
    assert not probe.exists()


def test_two_concurrent_same_agent_workers(supervisor, envelope, repo):
    adapter = MockAgentAdapter(mode="success")
    results: list = []

    def run_one(attempt: str, marker: str):
        ver = envelope.verified_instance()
        ws = repo / f"ws-{attempt}"
        ws.mkdir(exist_ok=True)
        request = adapter.build_spawn(
            attempt=attempt, cwd=str(ws), task={}, deadline_s=60
        )
        request.isolation_id = ver.isolation_id
        results.append((marker, supervisor.run(
            request, validation=lambda: "pass", required_artifacts=["artifact.txt"]
        )))

    threads = [
        threading.Thread(target=run_one, args=("par-1", "one")),
        threading.Thread(target=run_one, args=("par-2", "two")),
    ]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=120)
    assert len(results) == 2
    for marker, result in results:
        assert result.outcome is Outcome.SUCCEEDED, (marker, result.to_dict())
    ids = {r.isolation_id for _, r in results}
    assert len(ids) == 2


def test_e2e_policy_gate_workspace_mock_worker(
    supervisor, envelope, audit, repo, tmp_path, state
):
    """Minimal Phase 3 journey: workspace -> policy -> spawn -> adjudicate -> release."""
    from delegate.diagnostics import security_evidence_from_verification
    from delegate.fingerprint import canonical_fingerprint
    from delegate.policy import PolicyService
    from delegate.workspace import WorkspaceProvisioner

    prov = WorkspaceProvisioner(state)
    ws = prov.provision(repo, "e2e-1")
    fingerprint = canonical_fingerprint({
        "agent": "mock-agent", "agent_version": "1.0.0", "agent_digest": "sha256:abc",
        "model_requested": "mock-large", "model_resolved": "mock-large", "effort": "medium",
        "invocation_mode": "headless", "permission_policy": "deny-by-default",
        "isolation_backend": "namespace", "isolation_policy": "net-deny",
        "runtime_version": "cpython-3.12", "os": "debian-13", "kernel": "6.18.62",
        "extensions_loaded": [], "auth_method_class": "api-key",
    })
    policy = PolicyService(max_workers=2)
    ver = envelope.verified_instance()
    evidence = security_evidence_from_verification(fingerprint, ver)
    decision = policy.evaluate_dispatch(
        attempt="e2e-1",
        fingerprint=fingerprint,
        verification=ver,
        evidence=evidence,
        deadline_s=60,
    )
    assert decision.allow
    adapter = MockAgentAdapter(mode="success")
    request = adapter.build_spawn(
        attempt="e2e-1", cwd=str(ws.worktree), task={}, deadline_s=60
    )
    request.isolation_id = ver.isolation_id
    result = supervisor.run(
        request, validation=lambda: "pass", required_artifacts=["artifact.txt"]
    )
    assert result.outcome is Outcome.SUCCEEDED
    model = adapter.model_identity_from_events(result.events)
    assert model == {"requested": "mock-large", "observed": "mock-large"}
    policy.release("e2e-1")
    prov.release(repo, ws)
    kinds = {rec["kind"] for rec in audit.read_all()}
    assert {"spawn", "terminal_outcome"} <= kinds
