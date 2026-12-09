"""Agent adapter registry and the mock adapter (C-002 producer side).

Adapters own only protocol knowledge: they build argv and delegate event parsing
to the shared normalizer. They hold no policy authority.
"""

from __future__ import annotations

import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .events import SpawnRequest

MOCK_WORKER = Path(__file__).with_name("mock_worker.py")


@dataclass
class CapabilityDeclaration:
    """Declared (not observed) capabilities — evidence level: Declared until probed."""

    agent: str
    version: str
    headless: bool
    structured_output: bool
    session_resume: bool
    sandbox: str
    extra: dict[str, Any] = field(default_factory=dict)


class AgentAdapter:
    id: str = "abstract"
    capabilities: CapabilityDeclaration | None = None

    def build_spawn(
        self, attempt: str, cwd: str, task: dict[str, Any], deadline_s: int
    ) -> SpawnRequest:
        raise NotImplementedError

    def model_identity_from_events(self, events: list[dict]) -> dict[str, Any] | None:
        for event in events:
            if event.get("type") == "model_identity":
                return event.get("data")
        return None


class MockAgentAdapter(AgentAdapter):
    id = "mock-agent"

    capabilities = CapabilityDeclaration(
        agent="mock-agent",
        version="1.0.0",
        headless=True,
        structured_output=True,
        session_resume=False,
        sandbox="delegated (external envelope)",
    )

    def __init__(self, mode: str = "success", interpreter: str = sys.executable):
        self.mode = mode
        self.interpreter = interpreter

    def build_spawn(
        self, attempt: str, cwd: str, task: dict[str, Any], deadline_s: int
    ) -> SpawnRequest:
        return SpawnRequest(
            attempt=attempt,
            argv=[self.interpreter, str(MOCK_WORKER), "--mode", self.mode],
            cwd=cwd,
            deadline_s=deadline_s,
        )


ADAPTERS: dict[str, type[AgentAdapter]] = {
    MockAgentAdapter.id: MockAgentAdapter,
}


def get_adapter(agent_id: str) -> AgentAdapter:
    cls = ADAPTERS.get(agent_id)
    if cls is None:
        raise KeyError(f"no adapter registered for {agent_id!r}")
    return cls()
