"""Shared fixtures: disposable git repo, state dir, envelope, audit log, supervisor."""

from __future__ import annotations

import os
import shutil
import subprocess
import tempfile
from pathlib import Path

import pytest

from delegate.audit import AuditLog
from delegate.diagnostics import security_evidence_from_verification
from delegate.isolation import IsolationEnvelope, Verification
from delegate.supervisor import WorkerSupervisor


def make_verification(
    state: str = "VERIFIED",
    isolation_id: str = "iso-test-1",
    backend: str = "namespace",
    network: str = "deny",
) -> Verification:
    """A synthetic Verification for policy/contract tests. Only 'VERIFIED' with
    all canaries passing counts as verified, mirroring the envelope contract."""
    passed = {"net": "pass", "tmpfs_privacy": "pass", "env": "pass"}
    return Verification(
        isolation_id=isolation_id,
        backend=backend,
        state=state,
        network=network,
        canaries=passed if state == "VERIFIED" else {},
        error=None if state == "VERIFIED" else "canary failure",
    )


def make_evidence(fingerprint: str, verification: Verification):
    return security_evidence_from_verification(fingerprint, verification)


def _git(repo: Path, *args: str) -> None:
    subprocess.run(
        ["git", "-C", str(repo), *args],
        check=True,
        capture_output=True,
        env={
            "PATH": "/usr/bin:/bin:/usr/local/bin",
            "GIT_AUTHOR_NAME": "t",
            "GIT_AUTHOR_EMAIL": "t@example.com",
            "GIT_COMMITTER_NAME": "t",
            "GIT_COMMITTER_EMAIL": "t@example.com",
            "HOME": str(repo),
        },
    )


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    repo = tmp_path / "repo"
    repo.mkdir()
    _git(repo, "init", "-q")
    (repo / "README.md").write_text("seed\n", encoding="utf-8")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-qm", "seed")
    return repo


PERSIST_ROOT = Path(
    os.environ.get(
        "DELEGATE_PERSIST_ROOT",
        str(Path.home() / ".cache" / "delegate-test"),
    )
)


@pytest.fixture
def state() -> Path:
    """Persistent per-test state dir OUTSIDE /tmp: the namespace envelope overmounts
    /tmp with a private tmpfs, so worker-visible absolute paths (session stores, XDG
    data dirs) must live outside it or state would be silently ephemeral (S-2)."""
    PERSIST_ROOT.mkdir(parents=True, exist_ok=True)
    d = Path(tempfile.mkdtemp(prefix="delegate-state-", dir=str(PERSIST_ROOT)))
    yield d
    shutil.rmtree(d, ignore_errors=True)


@pytest.fixture
def audit(tmp_path: Path) -> AuditLog:
    return AuditLog(tmp_path / "audit.jsonl")


@pytest.fixture
def envelope(state: Path) -> IsolationEnvelope:
    return IsolationEnvelope(state, backend="namespace")


@pytest.fixture
def supervisor(envelope: IsolationEnvelope, audit: AuditLog, state: Path) -> WorkerSupervisor:
    return WorkerSupervisor(envelope, audit, state, grace_s=1.0)
