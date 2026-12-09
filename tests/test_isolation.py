"""Isolation envelope tests: verification, canaries, fail-closed behavior (S-2, S-3)."""

from __future__ import annotations

import pytest

from delegate.events import IsolationFailed
from delegate.isolation import IsolationEnvelope


def test_namespace_profile_verifies_with_all_canaries(envelope):
    ver = envelope.verified_instance()
    assert ver.verified
    assert ver.state == "VERIFIED"
    assert set(ver.canaries) == {"net", "tmpfs_privacy", "env"}
    assert all(v == "pass" for v in ver.canaries.values())


def test_container_backend_fails_closed_on_this_host(state):
    envelope = IsolationEnvelope(state, backend="container")
    ver = envelope.verify()
    assert not ver.verified
    assert ver.state == "FAILED"


def test_failed_instance_cannot_back_dispatch(supervisor, envelope, repo):
    envelope.backend = "container"
    ver = envelope.verify()
    assert not ver.verified
    envelope.instances[ver.isolation_id] = ver
    from delegate.adapters import MockAgentAdapter

    request = MockAgentAdapter(mode="success").build_spawn(
        attempt="a1", cwd=str(repo), task={}, deadline_s=10
    )
    request.isolation_id = ver.isolation_id
    with pytest.raises(IsolationFailed):
        supervisor.run(request)


def test_spawn_without_isolation_refused(supervisor, repo):
    from delegate.adapters import MockAgentAdapter

    request = MockAgentAdapter(mode="success").build_spawn(
        attempt="a2", cwd=str(repo), task={}, deadline_s=10
    )
    with pytest.raises(IsolationFailed):
        supervisor.run(request)


def test_tmpfs_privacy_hides_host_tmp(state):
    """Host sentinel file in /tmp must be invisible inside the worker namespace."""
    import shutil
    import subprocess
    import tempfile
    from pathlib import Path

    from delegate.isolation import UNSHARE_BASE, WRAPPER_BODY

    wrapper = state / "tmp" / "probe.sh"
    wrapper.parent.mkdir(parents=True, exist_ok=True)
    wrapper.write_text(WRAPPER_BODY)
    wrapper.chmod(0o700)
    canary_dir = Path(tempfile.mkdtemp(prefix="delegate-probe-"))
    try:
        probe = canary_dir / "host_probe_marker"
        probe.write_text("host")
        result = subprocess.run(
            UNSHARE_BASE + [str(wrapper), "python3", "-c",
                            f"import os,sys;sys.exit(0 if not os.path.exists({str(probe)!r}) else 1)"],
            capture_output=True,
            text=True,
        )
        assert result.returncode == 0
    finally:
        shutil.rmtree(canary_dir, ignore_errors=True)


def test_namespace_envelope_refuses_state_dir_under_tmp(tmp_path):
    """FAIL-CLOSED (S-2): /tmp is overmounted with a private tmpfs, so persistent
    state under /tmp would be silently ephemeral. Verification must fail."""
    envelope = IsolationEnvelope(tmp_path / "state", backend="namespace")
    ver = envelope.verify()
    assert not ver.verified
    assert ver.state == "FAILED"
    assert "state_dir" in (ver.error or "")
