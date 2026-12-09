"""Runtime supervisor (C-002): safe spawn, bounded streaming, timeout, cancel, reaping.

Fail-closed: refuses to run unless the isolation instance passed in is VERIFIED.
"""

from __future__ import annotations

import os
import signal
import subprocess
import threading
import time
import uuid
from collections import deque
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Optional

from .audit import AuditLog
from .events import (
    Outcome,
    SpawnRequest,
    adjudicate,
    normalize_event_line,
)
from .events import IsolationFailed

LINE_CAP = 64 * 1024
RAW_CAPTURE_CAP = 4 * 1024 * 1024
EVENT_BUFFER = 5000
POLL_INTERVAL_S = 0.05
DEFAULT_GRACE_S = 5


@dataclass
class TerminalOutcome:
    attempt: str
    outcome: Outcome
    exit_code: Optional[int]
    evidence: list[str] = field(default_factory=list)
    events: list[dict] = field(default_factory=list)
    parse_error_count: int = 0
    truncated: bool = False
    reap_proof: bool = False
    duration_s: float = 0.0
    isolation_id: Optional[str] = None

    def to_dict(self) -> dict:
        return {
            "attempt": self.attempt,
            "outcome": self.outcome.value,
            "exit_code": self.exit_code,
            "evidence": self.evidence,
            "parse_error_count": self.parse_error_count,
            "truncated": self.truncated,
            "reap_proof": self.reap_proof,
            "duration_s": round(self.duration_s, 3),
            "isolation_id": self.isolation_id,
        }


class WorkerSupervisor:
    def __init__(
        self,
        envelope: IsolationEnvelope,
        audit: AuditLog,
        state_dir: Path,
        grace_s: float = DEFAULT_GRACE_S,
    ):
        self.envelope = envelope
        self.audit = audit
        self.state_dir = Path(state_dir)
        self.grace_s = grace_s
        self._cancelled: set[str] = set()
        self._procs: dict[str, subprocess.Popen] = {}

    def cancel(self, attempt: str) -> None:
        self._cancelled.add(attempt)
        proc = self._procs.get(attempt)
        if proc is not None and proc.poll() is None:
            self._terminate_tree(proc)

    def _terminate_tree(self, proc: subprocess.Popen) -> bool:
        """SIGTERM -> grace -> SIGKILL on the process group; always reap (S-4)."""
        try:
            pgid = os.getpgid(proc.pid)
        except (ProcessLookupError, PermissionError):
            pgid = proc.pid
        for sig in (signal.SIGTERM, signal.SIGKILL):
            try:
                os.killpg(pgid, sig)
            except (ProcessLookupError, PermissionError):
                pass
            if sig == signal.SIGTERM:
                deadline = time.monotonic() + self.grace_s
                while time.monotonic() < deadline and proc.poll() is None:
                    time.sleep(0.02)
        try:
            proc.wait(timeout=10)
        except subprocess.TimeoutExpired:
            pass
        return proc.poll() is not None

    def _stream_reader(
        self,
        stream,
        attempt: str,
        stream_name: str,
        events: deque,
        stats: dict,
        raw_fh,
        event_mapper=None,
    ) -> None:
        trunc = False
        for raw in iter(stream.readline, b""):
            stats["bytes"] += len(raw)
            if stats["bytes"] > RAW_CAPTURE_CAP and raw_fh is not None:
                trunc = True
                continue
            if len(raw) > LINE_CAP:
                raw = raw[:LINE_CAP]
                trunc = True
            line = raw.decode("utf-8", errors="replace")
            line = self.audit.redact(line)
            raw = line.encode("utf-8")
            if raw_fh is not None and stats["bytes"] <= RAW_CAPTURE_CAP:
                raw_fh.write(raw)
            line = line.rstrip("\n")
            if line.strip():
                mapper = event_mapper or normalize_event_line
                events.append(mapper(line, attempt, stats["seq"], stream_name))
            stats["seq"] += 1
            if stream_name == "event":
                stats["events_seen"] += 1
        if trunc:
            stats["truncated"] = True
        try:
            stream.close()
        except Exception:
            pass

    def run(
        self,
        request: SpawnRequest,
        validation: Optional[Callable[[], str]] = None,
        required_artifacts: Optional[list[str]] = None,
        event_mapper: Optional[Callable[[str, str, int, str], dict]] = None,
        home_dir: Optional[str] = None,
    ) -> TerminalOutcome:
        required_artifacts = required_artifacts or []
        if request.isolation_id is None:
            raise IsolationFailed("refusing to spawn without an isolation instance (S-3)")
        verification = self.envelope.instances.get(request.isolation_id)
        if verification is None or not verification.verified:
            raise IsolationFailed(
                "refusing to spawn: isolation instance not VERIFIED (S-3)"
            )

        started = time.monotonic()
        wrapper = self.state_dir / "tmp" / f"worker_wrapper_{uuid.uuid4().hex[:8]}.sh"
        wrapper.parent.mkdir(parents=True, exist_ok=True)
        from .isolation import WRAPPER_BODY

        wrapper.write_text(WRAPPER_BODY)
        wrapper.chmod(0o700)

        env = self.envelope.worker_env(
            {"DELEGATE_ATTEMPT": request.attempt, **request.env},
            home=home_dir or request.cwd,
        )
        argv = self.envelope.command_prefix() + [str(wrapper), *request.argv]

        raw_path = self.state_dir / "artifacts" / request.attempt / "raw-output.log"
        raw_path.parent.mkdir(parents=True, exist_ok=True)

        self.audit.emit("spawn", request.attempt, {"argv0": argv[0], "cwd": request.cwd})
        proc = subprocess.Popen(
            argv,
            cwd=request.cwd,
            env=env,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            start_new_session=True,
        )
        self._procs[request.attempt] = proc

        events: deque = deque(maxlen=EVENT_BUFFER)
        out_stats: dict = {"seq": 0, "bytes": 0, "truncated": False, "events_seen": 0}
        err_stats: dict = {"seq": 0, "bytes": 0, "truncated": False, "events_seen": 0}
        with raw_path.open("wb") as raw_fh:
            t_out = threading.Thread(
                target=self._stream_reader,
                args=(proc.stdout, request.attempt, "stdout", events, out_stats, raw_fh),
                kwargs={"event_mapper": event_mapper},
                daemon=True,
            )
            t_err = threading.Thread(
                target=self._stream_reader,
                args=(proc.stderr, request.attempt, "stderr", events, err_stats, raw_fh),
                kwargs={"event_mapper": event_mapper},
                daemon=True,
            )
            t_out.start()
            t_err.start()

            pre_terminal: Optional[Outcome] = None
            deadline = started + request.deadline_s
            while proc.poll() is None:
                if time.monotonic() >= deadline:
                    self._terminate_tree(proc)
                    pre_terminal = Outcome.TIMED_OUT
                    break
                if request.attempt in self._cancelled:
                    self._terminate_tree(proc)
                    pre_terminal = Outcome.CANCELLED
                    break
                time.sleep(POLL_INTERVAL_S)

            t_out.join(timeout=10)
            t_err.join(timeout=10)

        reap_proof = proc.poll() is not None
        self._procs.pop(request.attempt, None)
        duration = time.monotonic() - started

        exit_code = proc.returncode
        outcome, evidence = adjudicate(
            exit_code=exit_code if exit_code is not None else -1,
            validation=validation,
            pre_terminal=pre_terminal,
            required_artifacts=required_artifacts,
            worktree=request.cwd,
        )
        terminal = TerminalOutcome(
            attempt=request.attempt,
            outcome=outcome,
            exit_code=exit_code,
            evidence=evidence,
            events=list(events),
            parse_error_count=sum(
                1 for e in events if e["type"] == "parse_error"
            ),
            truncated=bool(out_stats["truncated"] or err_stats["truncated"]),
            reap_proof=reap_proof,
            duration_s=duration,
            isolation_id=request.isolation_id,
        )
        self.audit.emit("terminal_outcome", request.attempt, terminal.to_dict())
        return terminal
