"""H-02/H-05 — Stage/attempt identifier validation, workspace containment, full UUIDs."""

from __future__ import annotations

import re
import uuid

import pytest

from delegate.adapters import MockAgentAdapter
from delegate.audit import AuditLog
from delegate.diagnostics import EvidenceRegistry
from delegate.isolation import IsolationEnvelope
from delegate.orchestrator import DelegationOrchestrator, Stage
from delegate.policy import PolicyService
from delegate.supervisor import WorkerSupervisor
from delegate.workspace import (
    ATTEMPT_ID_PATTERN,
    STAGE_ID_PATTERN,
    WorkspaceProvisioner,
    validate_attempt_id,
    validate_stage_id,
)

UUID_HEX = "[0-9a-f]{32}"


@pytest.fixture
def registry(state):
    return EvidenceRegistry(state)


def _orchestrator(state, audit, registry, repo):
    envelope = IsolationEnvelope(state, backend="namespace")
    supervisor = WorkerSupervisor(envelope, audit, state, grace_s=1.0)
    return DelegationOrchestrator(
        state, audit, PolicyService(max_workers=4), envelope, supervisor, registry,
        repo_root=repo,
    )


# ---------------------------------------------------------------------------
# Identifier rule
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("valid", ["build", "a1", "Stage_2", "x.y-z_9", "A" * 100])
def test_h02_valid_stage_ids_accepted(valid):
    assert validate_stage_id(valid) == valid


@pytest.mark.parametrize(
    "invalid",
    [
        "", ".", "..", "../outside", "a/b", "a\\b", "/abs", "C:\\tmp",
        "-leading", ".hidden", "a\x00b", "a" * 101, "spa ce", "café", 42,
        "abc\n", "abc\t",
    ],
)
def test_h02_invalid_stage_ids_rejected(invalid):
    with pytest.raises(ValueError):
        validate_stage_id(invalid)


@pytest.mark.parametrize("invalid", ["", ".", "..", "../outside", "a/b", "a\x00b", "a" * 201])
def test_h02_invalid_attempt_ids_rejected(invalid):
    with pytest.raises(ValueError):
        validate_attempt_id(invalid)


def test_h02_attempt_pattern_allows_composed_full_uuid_attempt():
    attempt = f"build-20261208T120000Z-{uuid.uuid4().hex}"
    assert ATTEMPT_ID_PATTERN.match(attempt)
    assert validate_attempt_id(attempt) == attempt


# ---------------------------------------------------------------------------
# Provisioner boundary
# ---------------------------------------------------------------------------

def test_h02_provisioner_rejects_invalid_attempt_without_side_effects(state, repo):
    prov = WorkspaceProvisioner(state)
    for bad in ["../evil", "a/b", "", ".", "..", "x\x00y"]:
        with pytest.raises(ValueError):
            prov.provision(repo, bad)
    assert list((state / "worktrees").glob("*")) == []
    assert list((state / "artifacts").glob("*")) == []


def test_h02_symlinked_worktree_destination_rejected(state, repo):
    (state / "worktrees").mkdir(parents=True, exist_ok=True)
    outside = state / "outside-target"
    outside.mkdir()
    (state / "worktrees" / "evil-1").symlink_to(outside)
    prov = WorkspaceProvisioner(state)
    with pytest.raises(Exception):
        prov.provision(repo, "evil-1")
    assert (state / "worktrees" / "evil-1").is_symlink()
    assert list((state / "artifacts").glob("*")) == []


def test_h02_symlinked_artifact_destination_rejected(state, repo):
    (state / "artifacts").mkdir(parents=True, exist_ok=True)
    outside = state / "outside-artifacts"
    outside.mkdir()
    (state / "artifacts" / "evil-2").symlink_to(outside)
    prov = WorkspaceProvisioner(state)
    with pytest.raises(Exception):
        prov.provision(repo, "evil-2")
    assert (state / "artifacts" / "evil-2").is_symlink()
    assert list((state / "worktrees").glob("*")) == []


def test_h02_resolved_paths_remain_inside_roots(state, repo):
    prov = WorkspaceProvisioner(state)
    ws = prov.provision(repo, "inside-1")
    root = (state / "worktrees").resolve()
    assert ws.worktree.resolve().is_relative_to(root)
    assert (state / "artifacts" / "inside-1").resolve().is_relative_to(
        (state / "artifacts").resolve()
    )


# ---------------------------------------------------------------------------
# Orchestrator boundary
# ---------------------------------------------------------------------------

def _stage(sid: str, **kwargs) -> Stage:
    kwargs.setdefault("required_artifacts", ["artifact.txt"])
    kwargs.setdefault("validation", lambda: "pass")
    return Stage(id=sid, prompt="produce artifact", candidates=["mock-agent"], **kwargs)


@pytest.mark.parametrize("bad_id", ["../outside", "a/b", "", ".", "x" * 101, "-bad"])
def test_h02_invalid_stage_id_blocks_before_any_side_effect(
    state, audit, registry, repo, bad_id
):
    orch = _orchestrator(state, audit, registry, repo)
    results = orch.run_plan([_stage(bad_id)], {"mock-agent": MockAgentAdapter()})
    assert results[bad_id].state == "blocked"
    assert results[bad_id].skipped_reason.startswith("invalid_stage_id")
    assert list((state / "worktrees").glob("*")) == []
    assert list((state / "artifacts").glob("*")) == []
    assert not (state / "homes").exists()
    assert orch.policy.active_workers == []
    kinds = {rec["kind"] for rec in audit.read_all()}
    assert "spawn" not in kinds


def test_h05_attempt_id_contains_full_uuid4(state, audit, registry, repo):
    orch = _orchestrator(state, audit, registry, repo)
    results = orch.run_plan([_stage("uuidchk")], {"mock-agent": MockAgentAdapter()})
    attempt = results["uuidchk"].attempt
    assert attempt == results["uuidchk"].attempt
    suffix = attempt.rsplit("-", 1)[-1]
    assert re.fullmatch(UUID_HEX, suffix)
    assert uuid.UUID(hex=suffix).version == 4
    assert "/" not in attempt and "\\" not in attempt and "\x00" not in attempt
    assert attempt.startswith("uuidchk-")


def test_h05_distinct_attempts_and_retry_identity(state, audit, registry, repo):
    orch = _orchestrator(state, audit, registry, repo)
    first = orch.run_plan([_stage("retry")], {"mock-agent": MockAgentAdapter()})
    second = orch.run_plan([_stage("retry")], {"mock-agent": MockAgentAdapter()})
    assert first["retry"].attempt != second["retry"].attempt
    assert orch.results["retry"].attempt == second["retry"].attempt


def test_h05_workspace_paths_derive_from_the_same_attempt(state, audit, registry, repo):
    orch = _orchestrator(state, audit, registry, repo)
    results = orch.run_plan([_stage("wspath")], {"mock-agent": MockAgentAdapter()})
    attempt = results["wspath"].attempt
    assert results["wspath"].workspace.endswith(attempt)
    assert results["wspath"].workspace_branch == f"delegate/{attempt}"
