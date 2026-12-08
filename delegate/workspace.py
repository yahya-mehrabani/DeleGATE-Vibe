"""Workspace provisioner (C-004): per-attempt git worktree + artifact dir, idempotent cleanup."""

from __future__ import annotations

import subprocess
from dataclasses import dataclass
from pathlib import Path

from .events import IsolationFailed


@dataclass
class Workspace:
    worktree: Path
    branch: str
    artifact_dir: Path
    owner: str


class WorkspaceProvisioner:
    def __init__(self, state_dir: Path):
        self.state_dir = Path(state_dir)
        self.worktrees_root = self.state_dir / "worktrees"
        self.artifacts_root = self.state_dir / "artifacts"

    def provision(self, repo_root: Path, attempt: str, base_ref: str = "HEAD") -> Workspace:
        repo_root = Path(repo_root).resolve()
        worktree = self.worktrees_root / attempt
        artifact_dir = self.artifacts_root / attempt
        artifact_dir.mkdir(parents=True, exist_ok=True)
        branch = f"delegate/{attempt}"
        if not worktree.exists():
            self._git(
                repo_root,
                ["worktree", "add", "-b", branch, str(worktree), base_ref],
            )
        return Workspace(
            worktree=worktree, branch=branch, artifact_dir=artifact_dir, owner=attempt
        )

    def release(self, repo_root: Path, workspace: Workspace) -> None:
        """Idempotent, root-scoped cleanup. Artifact dir is preserved."""
        repo_root = Path(repo_root).resolve()
        wt = workspace.worktree.resolve()
        root = self.worktrees_root.resolve()
        if root not in wt.parents:
            raise IsolationFailed(f"refusing to release path outside worktrees root: {wt}")
        if wt.exists():
            self._git(repo_root, ["worktree", "remove", "--force", str(wt)])
        self._git(repo_root, ["worktree", "prune"])
        if workspace.branch.startswith("delegate/"):
            branch_exists = (
                subprocess.run(
                    ["git", "-C", str(repo_root), "rev-parse", "--verify", workspace.branch],
                    capture_output=True,
                ).returncode
                == 0
            )
            if branch_exists:
                self._git(repo_root, ["branch", "-D", workspace.branch])

    @staticmethod
    def _git(repo_root: Path, args: list[str]) -> str:
        result = subprocess.run(
            ["git", "-C", str(repo_root), *args],
            capture_output=True,
            text=True,
        )
        if result.returncode != 0:
            raise RuntimeError(f"git {' '.join(args)} failed: {result.stderr.strip()}")
        return result.stdout.strip()
