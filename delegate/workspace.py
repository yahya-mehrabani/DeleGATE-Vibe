"""Workspace provisioner (C-004): per-attempt git worktree + artifact dir, idempotent cleanup."""

from __future__ import annotations

import re
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path

from .events import IsolationFailed

# One canonical identifier rule. A valid id is a single, relative, non-empty path
# component: it starts alphanumerically, contains only [A-Za-z0-9._-], never
# traverses ("." and ".." are rejected by the leading-alphanumeric rule), and is
# bounded in length. Identifiers are rejected, never sanitized.
STAGE_ID_PATTERN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,99}$")
# An attempt id is "<stage id>-<UTC timestamp>-<full uuid4 hex>", so its bound is
# the stage-id bound plus timestamp and UUID segments.
ATTEMPT_ID_PATTERN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,199}$")


def _validate_identifier(value: str, pattern: re.Pattern, kind: str) -> str:
    if not isinstance(value, str) or not value or "\x00" in value:
        raise ValueError(f"invalid {kind}: must be a non-empty string without NUL")
    # fullmatch (not match+`$`): a trailing newline must not sneak past the anchor.
    if not pattern.fullmatch(value):
        raise ValueError(
            f"invalid {kind} {value!r}: must match {pattern.pattern} "
            "(single path component, no separators or traversal)"
        )
    return value


def validate_stage_id(stage_id: str) -> str:
    return _validate_identifier(stage_id, STAGE_ID_PATTERN, "stage id")


def validate_attempt_id(attempt: str) -> str:
    return _validate_identifier(attempt, ATTEMPT_ID_PATTERN, "attempt id")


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

    def _ensure_contained(self, root: Path, candidate: Path, kind: str) -> None:
        """Refuse destinations that resolve outside the root or are symlinks.

        Path validation bounds the blast radius of a bad identifier; it is not a
        substitute for complete filesystem confinement (see threat model T2).
        """
        root_resolved = root.resolve()
        if candidate.is_symlink():
            raise IsolationFailed(
                f"refusing symlinked {kind} destination inside provisioner root: {candidate}"
            )
        if candidate.exists():
            resolved = candidate.resolve()
            if resolved == root_resolved or root_resolved not in resolved.parents:
                raise IsolationFailed(
                    f"refusing {kind} destination outside provisioner root: {candidate}"
                )

    def provision(self, repo_root: Path, attempt: str, base_ref: str = "HEAD") -> Workspace:
        validate_attempt_id(attempt)
        repo_root = Path(repo_root).resolve()
        worktree = self.worktrees_root / attempt
        artifact_dir = self.artifacts_root / attempt
        self._ensure_contained(self.worktrees_root, worktree, "worktree")
        self._ensure_contained(self.artifacts_root, artifact_dir, "artifact dir")
        created_artifact_dir = not artifact_dir.exists()
        artifact_dir.mkdir(parents=True, exist_ok=True)
        branch = f"delegate/{attempt}"
        if not worktree.exists():
            try:
                self._git(
                    repo_root,
                    ["worktree", "add", "-b", branch, str(worktree), base_ref],
                )
            except Exception:
                if created_artifact_dir:
                    shutil.rmtree(artifact_dir, ignore_errors=True)
                subprocess.run(
                    ["git", "-C", str(repo_root), "worktree", "prune"],
                    capture_output=True,
                )
                raise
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
