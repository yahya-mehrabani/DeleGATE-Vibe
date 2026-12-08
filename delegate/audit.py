"""Append-only, redacted audit/event log (C-002 envelope, observability boundary)."""

from __future__ import annotations

import json
import threading
import time
from pathlib import Path
from typing import Any

DEFAULT_REDACTION_PATTERNS = ("SYNTH-SECRET",)


class AuditLog:
    """Single writer boundary. Every event passes through redaction exactly once."""

    def __init__(self, path: Path, redaction_values: tuple[str, ...] = ()):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        self._redactions = tuple(redaction_values) + DEFAULT_REDACTION_PATTERNS

    def redact(self, text: str) -> str:
        out = text
        for value in self._redactions:
            if value:
                out = out.replace(value, "[REDACTED]")
        return out

    def emit(self, kind: str, attempt: str, data: dict[str, Any]) -> None:
        record = {
            "ts": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
            "kind": kind,
            "attempt": attempt,
            "data": data,
        }
        line = self.redact(json.dumps(record, sort_keys=True, default=str))
        with self._lock:
            with self.path.open("a", encoding="utf-8") as fh:
                fh.write(line + "\n")

    def read_all(self) -> list[dict[str, Any]]:
        if not self.path.exists():
            return []
        records = []
        for line in self.path.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            try:
                records.append(json.loads(line))
            except json.JSONDecodeError:
                records.append({"kind": "corrupt_record", "raw_length": len(line)})
        return records
