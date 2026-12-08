"""C-002 normalized events, terminal outcomes, and spawn requests (contracts v1)."""

from __future__ import annotations

import json
import os
import time
from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path
from typing import Any, Callable, Optional

OUTCOMES = (
    "succeeded",
    "failed",
    "blocked",
    "partial",
    "cancelled",
    "timed_out",
    "unknown",
)

EVENT_TYPES = ("text", "model_identity", "tool_request", "status", "parse_error")
STREAMS = ("stdout", "stderr", "event")

TRUST_LEVEL = "untrusted"


class Outcome(str, Enum):
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    BLOCKED = "blocked"
    PARTIAL = "partial"
    CANCELLED = "cancelled"
    TIMED_OUT = "timed_out"
    UNKNOWN = "unknown"


class PolicyDenied(Exception):
    def __init__(self, reason_code: str, reasons: list[str]):
        super().__init__(f"{reason_code}: {'; '.join(reasons)}")
        self.reason_code = reason_code
        self.reasons = reasons


class IsolationFailed(Exception):
    pass


@dataclass
class SpawnRequest:
    """C-002 spawn request. Built by the orchestrator; consumed by the supervisor."""

    attempt: str
    argv: list[str]
    cwd: str
    env: dict[str, str] = field(default_factory=dict)
    isolation_id: Optional[str] = None
    deadline_s: int = 600
    stdout_bound: int = 1_048_576

    def __post_init__(self) -> None:
        if not self.attempt or not self.argv or not self.cwd:
            raise ValueError("attempt, argv and cwd are required")
        if self.deadline_s <= 0:
            raise ValueError("deadline_s must be positive")
        if any("\x00" in a for a in self.argv):
            raise ValueError("argv entries must not contain NUL bytes")


def normalize_event_line(line: str, attempt: str, seq: int, stream: str) -> dict[str, Any]:
    """Adapter-side normalization of one raw worker line into a C-002 event.

    Unparseable lines become parse_error events; they never abort the stream.
    """
    ts = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    if stream not in STREAMS:
        stream = "stdout"
    try:
        data = json.loads(line)
        if not isinstance(data, dict):
            raise ValueError("event payload must be an object")
        etype = data.get("type")
        if etype not in EVENT_TYPES:
            raise ValueError(f"unknown event type {etype!r}")
        return {
            "v": 1,
            "attempt": attempt,
            "seq": seq,
            "stream": stream,
            "type": etype,
            "data": data.get("data", {}),
            "ts": ts,
        }
    except (ValueError, json.JSONDecodeError) as exc:
        return {
            "v": 1,
            "attempt": attempt,
            "seq": seq,
            "stream": stream,
            "type": "parse_error",
            "data": {"error": str(exc), "line_length": len(line)},
            "ts": ts,
        }


def env_allowlist(
    extra: dict[str, str], allowed_keys: set[str], worktree: str
) -> dict[str, str]:
    """Strip the inherited environment down to an allowlist (threats T2, T7, S-1)."""
    env = {k: v for k, v in os.environ.items() if k in allowed_keys}
    env["HOME"] = worktree
    env.update({k: v for k, v in extra.items() if k not in ("HOME",)})
    return env


def adjudicate(
    exit_code: int,
    validation: Optional[Callable[[], str]],
    pre_terminal: Optional[Outcome],
    required_artifacts: list[str],
    worktree: str,
) -> tuple[Outcome, list[str]]:
    """Truthful terminal adjudication.

    Exit code and worker self-reports are inputs, never verdicts. ``validation`` returns
    'pass' or a failure reason; required artifacts must exist in the worktree.
    """
    evidence: list[str] = []
    if pre_terminal is not None:
        if pre_terminal in (Outcome.TIMED_OUT, Outcome.CANCELLED):
            evidence.append("reap_proof")
            return pre_terminal, evidence
    evidence.append("exit_code_observed")
    missing = [rel for rel in required_artifacts if not (Path(worktree) / rel).exists()]
    if missing:
        return Outcome.FAILED, evidence + [f"missing_artifact:{rel}" for rel in missing]
    if validation is None:
        return Outcome.UNKNOWN, evidence + ["no_validation"]
    verdict = validation()
    if verdict == "pass":
        evidence.append("validation_report")
        if exit_code == 0:
            return Outcome.SUCCEEDED, evidence
        return Outcome.PARTIAL, evidence + [f"exit_code_{exit_code}"]
    return Outcome.FAILED, evidence + [f"validation_failed:{verdict}"]
