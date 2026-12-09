"""OpenCode CLI adapter (operationally verified v2.4.6, no-auth free models).

Maps OpenCode's `run --format json` JSONL envelope onto C-002 events. Holds
protocol knowledge only — no policy authority.
"""

from __future__ import annotations

import json
import os
import shutil
import time
from pathlib import Path
from typing import Any, Optional

from .adapters import ADAPTERS, CapabilityDeclaration, AgentAdapter
from .events import SpawnRequest

OPENCODE_EVENT_TYPES = {
    "step_start": "status",
    "step_finish": "status",
    "text": "text",
    "tool_call": "tool_request",
    "tool_use": "tool_request",
}


def find_opencode() -> Optional[str]:
    found = shutil.which("opencode")
    if found:
        return found
    local = Path.home() / ".local" / "bin" / "opencode"
    return str(local) if local.exists() else None


def map_opencode_line(line: str, attempt: str, seq: int, stream: str) -> dict[str, Any]:
    """Adapter-specific normalization: OpenCode envelope -> C-002 event."""
    ts = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    base = {"v": 1, "attempt": attempt, "seq": seq, "stream": stream, "ts": ts}
    try:
        raw = json.loads(line)
        if not isinstance(raw, dict):
            raise ValueError("payload must be an object")
        etype = OPENCODE_EVENT_TYPES.get(raw.get("type"))
        if etype is None:
            etype = "status"
        data: dict[str, Any] = {"opencode_type": raw.get("type")}
        part = raw.get("part") or {}
        if raw.get("type") == "text":
            data["text"] = part.get("text", "")
        if raw.get("type") == "step_finish":
            data["reason"] = part.get("reason")
            data["cost"] = part.get("cost")
            data["tokens"] = part.get("tokens")
        if raw.get("sessionID"):
            data["session_id"] = raw["sessionID"]
        return {**base, "type": etype, "data": data}
    except (ValueError, json.JSONDecodeError) as exc:
        return {
            **base,
            "type": "parse_error",
            "data": {"error": str(exc), "line_length": len(line)},
        }


class OpenCodeAdapter(AgentAdapter):
    id = "opencode"

    capabilities = CapabilityDeclaration(
        agent="opencode",
        version="2.4.6",
        headless=True,
        structured_output=True,
        session_resume=True,
        sandbox="none observed (external envelope required)",
    )

    def __init__(self, binary: Optional[str] = None, model: Optional[str] = None):
        self.binary = binary or find_opencode()
        self.model = model

    @property
    def available(self) -> bool:
        return bool(self.binary)

    def build_spawn(
        self, attempt: str, cwd: str, task: dict[str, Any], deadline_s: int
    ) -> SpawnRequest:
        if not self.binary:
            raise RuntimeError("opencode binary not found")
        argv = [self.binary, "run", "--format", "json"]
        if self.model:
            argv += ["-m", self.model]
        session = task.get("session")
        if session:
            argv += ["-s", str(session)]
        argv.append(str(task.get("prompt", "")))
        return SpawnRequest(
            attempt=attempt,
            argv=argv,
            cwd=cwd,
            deadline_s=deadline_s,
        )

    @staticmethod
    def map_line(line: str, attempt: str, seq: int, stream: str) -> dict[str, Any]:
        return map_opencode_line(line, attempt, seq, stream)

    def model_identity_from_events(self, events: list[dict]) -> dict[str, Any] | None:
        requested = self.model
        observed: Optional[str] = None
        session_id: Optional[str] = None
        for event in events:
            data = event.get("data", {})
            if data.get("session_id"):
                session_id = data["session_id"]
        return {
            "requested": requested,
            "observed": observed,
            "session_id": session_id,
            "note": "observed model id not present in v2.4.6 event envelope; "
            "recorded as Unknown per evidence rules",
        }

    def last_session_id(self, events: list[dict]) -> Optional[str]:
        for event in reversed(events):
            sid = event.get("data", {}).get("session_id")
            if sid:
                return sid
        return None


ADAPTERS[OpenCodeAdapter.id] = OpenCodeAdapter
