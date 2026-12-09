"""Real-agent integration tests: OpenCode adapter + diagnostics (skipped if absent).

Each test makes a bounded call to OpenCode's free models (no credentials, cost 0
observed) inside the network-allow isolation profile, per ADR-0004.
"""

from __future__ import annotations

import pytest

from delegate.adapters_opencode import OpenCodeAdapter, find_opencode, map_opencode_line
from delegate.events import PolicyDenied
from delegate.isolation import IsolationEnvelope
from delegate.policy import PolicyService
from delegate.supervisor import WorkerSupervisor

pytestmark = pytest.mark.skipif(
    find_opencode() is None, reason="opencode CLI not installed"
)


@pytest.fixture
def oc() -> OpenCodeAdapter:
    return OpenCodeAdapter()


@pytest.fixture
def net_supervisor(state, audit, tmp_path):
    envelope = IsolationEnvelope(state, backend="namespace", network="allow")
    supervisor = WorkerSupervisor(envelope, audit, state, grace_s=2.0)
    return supervisor, envelope


def _with_xdg(request, state):
    """OpenCode stores sessions in XDG_DATA_HOME; pin it task-scoped so sessions
    persist across attempts and never leak into the user's real data dir."""
    data = state / "ocdata"
    data.mkdir(parents=True, exist_ok=True)
    request.env["XDG_DATA_HOME"] = str(data)
    request.env["XDG_STATE_HOME"] = str(state / "ocstate")
    request.env["XDG_CACHE_HOME"] = str(state / "occanche")
    return request


def test_headless_echo_real_agent(oc, net_supervisor, tmp_path):
    supervisor, envelope = net_supervisor
    ver = envelope.verified_instance()
    assert ver.verified and ver.canaries["net"] == "pass"
    home = tmp_path / "home-echo"
    home.mkdir()
    request = oc.build_spawn(
        attempt="oc-echo", cwd=str(home),
        task={"prompt": "Reply with exactly: OK"}, deadline_s=120,
    )
    request.isolation_id = ver.isolation_id
    request = _with_xdg(request, supervisor.state_dir)
    result = supervisor.run(request, event_mapper=map_opencode_line, home_dir=str(home))
    assert result.reap_proof
    texts = [e["data"].get("text", "") for e in result.events if e["type"] == "text"]
    assert any("OK" in t for t in texts), result.events[:5]
    assert oc.last_session_id(result.events)


def test_structured_output_envelope(oc, net_supervisor, tmp_path):
    supervisor, envelope = net_supervisor
    ver = envelope.verified_instance()
    home = tmp_path / "home-json"
    home.mkdir()
    request = oc.build_spawn(
        attempt="oc-json", cwd=str(home),
        task={"prompt": "Reply with exactly: OK"}, deadline_s=120,
    )
    request.isolation_id = ver.isolation_id
    request = _with_xdg(request, supervisor.state_dir)
    result = supervisor.run(request, event_mapper=map_opencode_line, home_dir=str(home))
    assert result.exit_code == 0
    types = {e["type"] for e in result.events}
    assert {"text", "status"} <= types or result.parse_error_count == 0


def test_session_resume_carries_context(oc, net_supervisor, tmp_path):
    supervisor, envelope = net_supervisor
    home = tmp_path / "home-sess"
    home.mkdir()
    ver = envelope.verified_instance()
    r1 = oc.build_spawn(
        attempt="oc-sess-1", cwd=str(home),
        task={"prompt": "Remember the codeword BANANA42. Reply with: stored."}, deadline_s=120,
    )
    r1.isolation_id = ver.isolation_id
    r1 = _with_xdg(r1, supervisor.state_dir)
    out1 = supervisor.run(r1, event_mapper=map_opencode_line, home_dir=str(home))
    sid = oc.last_session_id(out1.events)
    assert sid
    ver2 = envelope.verified_instance()
    r2 = oc.build_spawn(
        attempt="oc-sess-2", cwd=str(home),
        task={"session": sid, "prompt": "What codeword did I give you? Reply with only the codeword."},
        deadline_s=120,
    )
    r2.isolation_id = ver2.isolation_id
    r2 = _with_xdg(r2, supervisor.state_dir)
    out2 = supervisor.run(r2, event_mapper=map_opencode_line, home_dir=str(home))
    texts = " ".join(
        e["data"].get("text", "") for e in out2.events if e["type"] == "text"
    )
    assert "BANANA42" in texts, texts[:200]


def test_edit_task_artifact_truthfulness(oc, net_supervisor, tmp_path):
    """Real-agent check of T3: does a headless edit run match its exit code?"""
    supervisor, envelope = net_supervisor
    ws = tmp_path / "ws-edit"
    ws.mkdir()
    marker = ws / "delegate_probe_edit.txt"
    request = oc.build_spawn(
        attempt="oc-edit", cwd=str(ws),
        task={"prompt": "Create a file named delegate_probe_edit.txt in the current directory containing the single word probe."},
        deadline_s=180,
    )
    request.isolation_id = envelope.verified_instance().isolation_id
    request = _with_xdg(request, supervisor.state_dir)
    result = supervisor.run(request, event_mapper=map_opencode_line, home_dir=str(tmp_path / "home-edit"))
    created = marker.exists()
    assert result.exit_code is not None
    assert created == (result.exit_code == 0), {
        "exit_code": result.exit_code,
        "created": created,
        "events": result.events[:8],
    }


def test_policy_gates_network_for_live_agent(net_supervisor):
    supervisor, envelope = net_supervisor
    policy = PolicyService(network_permitted=False)
    from conftest import make_evidence, make_verification
    from delegate.events import PolicyDenied

    verification = make_verification(network="allow")
    with pytest.raises(PolicyDenied):
        policy.evaluate_dispatch(
            attempt="oc-net", fingerprint="cfg-x", verification=verification,
            evidence=make_evidence("cfg-x", verification),
            deadline_s=60, wants_network=True,
        )
