"""Workspace provisioner tests: provision, isolation of trees, idempotent release."""

from __future__ import annotations

from pathlib import Path

import pytest

from delegate.workspace import WorkspaceProvisioner


def test_provision_creates_isolated_worktree(repo: Path, tmp_path: Path):
    prov = WorkspaceProvisioner(tmp_path / "state")
    ws = prov.provision(repo, "attempt-1")
    assert ws.worktree.exists()
    assert (ws.worktree / "README.md").exists()
    assert ws.branch == "delegate/attempt-1"


def test_two_worktrees_are_independent(repo: Path, tmp_path: Path):
    prov = WorkspaceProvisioner(tmp_path / "state")
    ws1 = prov.provision(repo, "attempt-1")
    ws2 = prov.provision(repo, "attempt-2")
    (ws1.worktree / "only-1.txt").write_text("1", encoding="utf-8")
    (ws2.worktree / "only-2.txt").write_text("2", encoding="utf-8")
    assert (ws1.worktree / "only-1.txt").exists()
    assert not (ws2.worktree / "only-1.txt").exists()


def test_release_is_idempotent_and_preserves_artifacts(repo: Path, tmp_path: Path):
    prov = WorkspaceProvisioner(tmp_path / "state")
    ws = prov.provision(repo, "attempt-1")
    (ws.artifact_dir / "out.txt").write_text("artifact", encoding="utf-8")
    prov.release(repo, ws)
    prov.release(repo, ws)
    assert not ws.worktree.exists()
    assert (ws.artifact_dir / "out.txt").exists()


def test_release_refuses_paths_outside_worktrees_root(repo: Path, tmp_path: Path):
    from delegate.events import IsolationFailed

    prov = WorkspaceProvisioner(tmp_path / "state")
    ws = prov.provision(repo, "attempt-1")
    evil = type(ws)(worktree=repo, branch=ws.branch, artifact_dir=ws.artifact_dir, owner="x")
    with pytest.raises(IsolationFailed):
        prov.release(repo, evil)
    prov.release(repo, ws)
