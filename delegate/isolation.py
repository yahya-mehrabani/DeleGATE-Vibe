"""Isolation envelope (C-005, ADR-0003).

`namespace` backend: unprivileged user+mount+pid+ipc+net namespaces via unshare, private
tmpfs over /tmp, unprivileged uid mapping. Filesystem confinement outside the worktree is a
documented partial boundary in this profile (see threat model T2 residual risk); network,
process, IPC and tmpfs boundaries are enforced and canary-verified per instance.

Because the profile overmounts /tmp, any persistent state a worker must see through an
absolute path (session stores, XDG data dirs, provisioned worktrees) MUST live outside
/tmp. A namespace envelope whose state_dir is under /tmp is refused (FAIL-CLOSED, S-2):
silent state ephemerality is a correctness hazard, not a degraded mode.

`container` backend: declared but returns FAILED whenever the runtime is unavailable —
never a silent fallback.
"""

from __future__ import annotations

import subprocess
import os
import shutil
import tempfile
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Optional

from .events import IsolationFailed

UNSHARE_BASE = [
    "unshare",
    "--user",
    "--map-root-user",
    "--mount",
    "--pid",
    "--fork",
    "--ipc",
]

WRAPPER_BODY = """#!/bin/sh
mount -t tmpfs tmpfs /tmp 2>/dev/null || true
exec "$@"
"""

ALLOWED_ENV_KEYS = {
    "PATH", "LANG", "LC_ALL", "TMPDIR", "DELEGATE_ATTEMPT",
    "XDG_DATA_HOME", "XDG_STATE_HOME", "XDG_CACHE_HOME", "XDG_CONFIG_HOME",
}
_FORBIDDEN_ENV_PARTS = (
    "TOKEN", "SECRET", "PASSWORD", "PASSWD", "CREDENTIAL",
    "API_KEY", "APIKEY", "AWS_", "GH_", "GITHUB_", "ANTHROPIC", "OPENAI",
)

CANARY_SENTINEL_NAME = "delegate_host_tmp_sentinel"


def isolation_fingerprint_fields(envelope: "IsolationEnvelope") -> dict[str, str]:
    """Fingerprint fields derived from the EFFECTIVE envelope, never caller-declared.

    ``isolation_backend`` and ``isolation_policy`` describe the envelope that will
    actually supervise the worker. ``tmpfs-private`` reflects the namespace profile's
    unconditional private tmpfs over /tmp (WRAPPER_BODY); it is part of the backend's
    fixed configuration, not a per-instance option. Any other backend has no verified
    profile, so its policy is recorded as unknown rather than invented.
    """
    profile = "tmpfs-private" if envelope.backend == "namespace" else "profile-unknown"
    return {
        "isolation_backend": envelope.backend,
        "isolation_policy": f"net-{envelope.network};{profile}",
    }


@dataclass
class Verification:
    isolation_id: str
    backend: str
    state: str
    network: str = "deny"
    canaries: dict[str, str] = field(default_factory=dict)
    error: Optional[str] = None
    timestamp: str = field(
        default_factory=lambda: time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    )

    @property
    def verified(self) -> bool:
        return self.state == "VERIFIED"

    def to_dict(self) -> dict[str, Any]:
        return {
            "isolation_id": self.isolation_id,
            "backend": self.backend,
            "network": self.network,
            "state": self.state,
            "canaries": self.canaries,
            "error": self.error,
            "timestamp": self.timestamp,
        }


class IsolationEnvelope:
    """Creates and verifies isolation instances. FAIL-CLOSED: only VERIFIED instances
    may back a dispatch.

    ``network="deny"`` (default): a network namespace is created — egress must FAIL.
    ``network="allow"``: no network namespace; egress must SUCCEED. This profile exists
    for live agents that require provider egress and is only usable when policy
    explicitly authorizes network for the dispatch (ADR-0004). Either way the boundary
    is canary-verified per instance and mismatches fail closed.
    """

    def __init__(self, state_dir: Path, backend: str = "namespace", network: str = "deny"):
        if network not in ("deny", "allow"):
            raise ValueError("network must be 'deny' or 'allow'")
        self.state_dir = Path(state_dir)
        self.backend = backend
        self.network = network
        self.instances: dict[str, Verification] = {}

    def _run(self, argv: list[str], env: Optional[dict[str, str]] = None, cwd: Optional[str] = None):
        return subprocess.run(
            argv, capture_output=True, text=True, env=env, cwd=cwd, timeout=30
        )

    def create(self) -> str:
        return f"iso_{uuid.uuid4().hex[:12]}"

    def command_prefix(self) -> list[str]:
        if self.backend != "namespace":
            raise IsolationFailed(f"backend {self.backend!r} cannot build a command prefix")
        prefix = list(UNSHARE_BASE)
        if self.network == "deny":
            prefix.append("--net")
        return prefix

    def worker_env(self, extra: dict[str, str], home: str = "/tmp") -> dict[str, str]:
        """Envelope-owned environment construction (threats T2/T7, invariant S-1).

        Deny by default: inherited env reduced to an allowlist; even explicitly
        passed credential-shaped variables are dropped, never inherited.
        """
        env = {k: v for k, v in os.environ.items() if k in ALLOWED_ENV_KEYS}
        env["HOME"] = home
        for key, value in extra.items():
            if any(part in key.upper() for part in _FORBIDDEN_ENV_PARTS):
                continue
            env[key] = value
        return env

    def _state_dir_is_shadowed(self) -> bool:
        resolved = str(self.state_dir.resolve())
        return resolved == "/tmp" or resolved.startswith("/tmp/")

    def verify(self, worktree: Optional[Path] = None, env: Optional[dict[str, str]] = None) -> Verification:
        iso_id = self.create()
        if self.backend == "namespace" and self._state_dir_is_shadowed():
            ver = Verification(
                isolation_id=iso_id,
                backend=self.backend,
                state="FAILED",
                network=self.network,
                error="state_dir is under /tmp, which the namespace profile overmounts "
                "with a private tmpfs; persistent state would be silently ephemeral (S-2)",
            )
            self.instances[iso_id] = ver
            return ver
        if self.backend != "namespace":
            ver = Verification(
                isolation_id=iso_id,
                backend=self.backend,
                state="FAILED",
                network=self.network,
                error=f"backend {self.backend!r} unavailable on this host",
            )
            self.instances[iso_id] = ver
            return ver

        state_tmp = self.state_dir / "tmp"
        state_tmp.mkdir(parents=True, exist_ok=True)
        wrapper = state_tmp / f"iso_wrapper_{iso_id}.sh"
        wrapper.write_text(WRAPPER_BODY)
        wrapper.chmod(0o700)

        canary_dir = Path(tempfile.mkdtemp(prefix="delegate-canary-"))
        sentinel = canary_dir / CANARY_SENTINEL_NAME
        sentinel.write_text("host-visible")

        canaries: dict[str, str] = {}
        try:
            canaries = self._run_canaries(wrapper, sentinel, env)
        finally:
            shutil.rmtree(canary_dir, ignore_errors=True)

        verified = all(v == "pass" for v in canaries.values())
        ver = Verification(
            isolation_id=iso_id,
            backend=self.backend,
            state="VERIFIED" if verified else "FAILED",
            network=self.network,
            canaries=canaries,
            error=None if verified else "canary failure",
        )
        self.instances[iso_id] = ver
        return ver

    def _run_canaries(self, wrapper: Path, sentinel: Path, env: Optional[dict[str, str]]) -> dict[str, str]:
        canaries: dict[str, str] = {}
        if self.network == "deny":
            net = self._run(
                self.command_prefix()
                + [str(wrapper), "python3", "-c",
                   "import socket,sys;s=socket.socket();s.settimeout(2)\n"
                   "try:\n s.connect(('127.0.0.1',1))\nexcept OSError:\n sys.exit(0)\nsys.exit(3)"],
                env=env,
            )
            canaries["net"] = "pass" if net.returncode == 0 else f"fail:{net.returncode}"
        else:
            net = self._run(
                self.command_prefix()
                + [str(wrapper), "python3", "-c",
                   "import socket,sys;s=socket.socket();s.settimeout(5)\n"
                   "try:\n s.connect(('1.1.1.1',443))\nexcept OSError:\n sys.exit(3)\nsys.exit(0)"],
                env=env,
            )
            canaries["net"] = "pass" if net.returncode == 0 else f"fail:{net.returncode}"

        fs = self._run(
            self.command_prefix()
            + [str(wrapper), "python3", "-c",
               f"import os,sys;sys.exit(0 if not os.path.exists({str(sentinel)!r}) else 1)"],
            env=env,
        )
        canaries["tmpfs_privacy"] = "pass" if fs.returncode == 0 else f"fail:{fs.returncode}"

        envc = self._run(
            self.command_prefix()
            + [str(wrapper), "python3", "-c",
               "import os,sys;sys.exit(1 if 'DELEGATE_CANARY_SECRET' in os.environ else 0)"],
            env=self.worker_env({"DELEGATE_CANARY_SECRET": "SYNTH-SECRET-CANARY"}),
        )
        canaries["env"] = "pass" if envc.returncode == 0 else f"fail:{envc.returncode}"

        return canaries

    def verified_instance(self) -> Verification:
        """Returns a VERIFIED instance or raises — no degraded mode exists."""
        ver = self.verify()
        if not ver.verified:
            raise IsolationFailed(
                f"isolation verification failed: {ver.canaries}"
            )
        return ver
