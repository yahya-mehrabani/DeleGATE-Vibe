"""Orchestrator x WorkspaceProvisioner (C-004) integration tests (WS-01..WS-04)."""

from __future__ import annotations

from pathlib import Path

import pytest

from delegate.adapters import MockAgentAdapter
from delegate.audit import AuditLog
from delegate.diagnostics import EvidenceRegistry
from delegate.isolation import IsolationEnvelope
from delegate.orchestrator import DelegationOrchestrator, Stage
from delegate.policy import PolicyService
from delegate.supervisor import WorkerSupervisor
from delegate.workspace import WorkspaceProvisioner


class SpyProvisioner(WorkspaceProvisioner):
    def __init__(self, state_dir):
        super().__init__(state_dir)
        self.provisioned: list[str] = []
        self.released: list[str] = []

    def provision(self, repo_root, attempt, base_ref="HEAD"):
        ws = super().provision(repo_root, attempt, base_ref)
        self.provisioned.append(attempt)
        return ws

    def release(self, repo_root, workspace):
        self.released.append(workspace.owner)
        return super().release(repo_root, workspace)


class SpySupervisor(WorkerSupervisor):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.spawn_count = 0

    def run(self, request, **kwargs):
        self.spawn_count += 1
        return super().run(request, **kwargs)


def _stage(sid: str, **kwargs) -> Stage:
    kwargs.setdefault("required_artifacts", ["artifact.txt"])
    kwargs.setdefault("validation", lambda: "pass")
    return Stage(id=sid, prompt="produce artifact", candidates=["mock-agent"], **kwargs)


@pytest.fixture
def registry(state):
    return EvidenceRegistry(state)


def _orchestrator(state, audit, registry, repo, provisioner=None, supervisor=None):
    envelope = IsolationEnvelope(state, backend="namespace")
    sup = supervisor or SpySupervisor(envelope, audit, state, grace_s=1.0)
    prov = provisioner or SpyProvisioner(state)
    return DelegationOrchestrator(
        state, audit, PolicyService(max_workers=4), envelope, sup, registry,
        repo_root=repo, provisioner=prov,
    ), prov, sup


def test_ws01_dispatch_uses_provisioner_no_mkdir_fallback(state, audit, registry, repo):
    orch, prov, sup = _orchestrator(state, audit, registry, repo)
    results = orch.run_plan([_stage("w1")], {"mock-agent": MockAgentAdapter()})
    assert results["w1"].state == "succeeded"
    assert len(prov.provisioned) == 1
    assert results["w1"].attempt == prov.provisioned[0]
    assert not (state / "workspaces").exists()


def test_ws02_per_attempt_worktrees_are_distinct(state, audit, registry, repo):
    orch, prov, sup = _orchestrator(state, audit, registry, repo)
    results = orch.run_plan(
        [_stage("w1"), _stage("w2")], {"mock-agent": MockAgentAdapter()}, max_parallel=2
    )
    assert results["w1"].state == "succeeded"
    assert results["w2"].state == "succeeded"
    assert results["w1"].workspace != results["w2"].workspace
    assert results["w1"].workspace_branch != results["w2"].workspace_branch
    assert Path(results["w1"].workspace).exists()
    assert Path(results["w2"].workspace).exists()
    assert not Path(results["w1"].workspace).samefile(results["w2"].workspace)


def test_ws03_worktree_survives_until_human_decision(state, audit, registry, repo):
    orch, prov, sup = _orchestrator(state, audit, registry, repo)
    results = orch.run_plan([_stage("review")], {"mock-agent": MockAgentAdapter()})
    assert results["review"].state == "succeeded"
    worktree = Path(results["review"].workspace)
    assert prov.released == []
    decided = orch.decide(
        "review", accept=True, reason="ok",
        attempt=results["review"].attempt, workspace=results["review"].workspace,
    )
    assert decided.state == "accepted"
    assert worktree.exists()
    assert (worktree / "artifact.txt").exists()
    assert prov.released == []


def test_ws04_provisioning_failure_spawns_nothing_and_leaves_no_partial_state(
    state, audit, registry, tmp_path
):
    not_a_repo = tmp_path / "not-a-repo"
    not_a_repo.mkdir()
    orch, prov, sup = _orchestrator(state, audit, registry, not_a_repo)
    results = orch.run_plan([_stage("badrepo")], {"mock-agent": MockAgentAdapter()})
    assert results["badrepo"].state == "blocked"
    assert results["badrepo"].skipped_reason == "workspace_provision_failed"
    assert sup.spawn_count == 0
    assert orch.policy.active_workers == []
    assert list((state / "worktrees").glob("*")) == []
    assert list((state / "artifacts").glob("*")) == []
