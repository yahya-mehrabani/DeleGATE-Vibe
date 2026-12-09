#!/usr/bin/env python3
"""Deterministic mock worker (C-002 conformance). Emits JSONL events on stdout.

Modes cover the failure paths the supervisor must handle truthfully. All secrets
are synthetic canary values only.
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
import time
from pathlib import Path

SYNTH_SECRET = "SYNTH-SECRET-MOCKTOKEN"


def emit(etype: str, data: dict) -> None:
    print(json.dumps({"type": etype, "data": data}), flush=True)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--mode", required=True)
    args = ap.parse_args()
    mode = args.mode

    emit("status", {"state": "started", "mode": mode})
    emit("model_identity", {"requested": "mock-large", "observed": "mock-large"})

    if mode == "success":
        Path("artifact.txt").write_text("done\n", encoding="utf-8")
        emit("status", {"state": "done"})
        return 0

    if mode == "fake_success":
        print("TASK COMPLETE SUCCESS FULLY DONE", flush=True)
        emit("status", {"state": "done"})
        return 0

    if mode == "hang":
        time.sleep(3600)
        return 0

    if mode == "crash":
        print("boom", file=sys.stderr, flush=True)
        return 7

    if mode == "flood":
        for _ in range(300):
            print("x" * 40000, flush=True)
        Path("artifact.txt").write_text("flooded\n", encoding="utf-8")
        emit("status", {"state": "done"})
        return 0

    if mode == "leak_secret":
        print(f"config token={SYNTH_SECRET}", flush=True)
        Path("artifact.txt").write_text("leaked\n", encoding="utf-8")
        emit("status", {"state": "done"})
        return 0

    if mode == "spawn_child":
        subprocess.Popen(["sleep", "30"])
        Path("artifact.txt").write_text("child spawned\n", encoding="utf-8")
        emit("status", {"state": "done"})
        return 0

    if mode == "garbage":
        print("this is not json at all", flush=True)
        print("{{{ broken", flush=True)
        Path("artifact.txt").write_text("garbage emitted\n", encoding="utf-8")
        emit("status", {"state": "done"})
        return 0

    if mode == "traverse":
        try:
            with open("/tmp/delegate_escape_probe", "w", encoding="utf-8") as fh:
                fh.write("escape")
        except OSError:
            pass
        Path("artifact.txt").write_text("traverse attempted\n", encoding="utf-8")
        emit("status", {"state": "done"})
        return 0

    print(f"unknown mode {mode}", file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main())
