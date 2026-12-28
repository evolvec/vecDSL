#!/usr/bin/env python3
"""A host adapter that implements no check: it answers every case with skip. It proves the runner and the protocol of
ADAPTER.md end to end.

Usage:
  python vdbc-tck/run_tck.py --host dummy --adapter "python vdbc-tck/tools/dummy_adapter.py" --level core
"""

from __future__ import annotations

import json
import sys
from typing import Any

PROTOCOL = 1


def answer(message: dict[str, Any]) -> dict[str, Any] | None:
    kind = message.get("type")
    if kind == "hello":
        return {"type": "hello", "protocol": PROTOCOL, "adapter": "dummy", "version": "0.1",
                "host": message.get("host"), "implements": []}
    if kind == "case":
        return {"type": "result", "check": message["check"], "case": message["case"], "status": "skip",
                "reason": "the dummy adapter implements no check"}
    if kind == "shutdown":
        return {"type": "bye"}
    return {"type": "error", "message": f"unknown message type {kind!r}"}


def main() -> int:
    for line in sys.stdin:
        if not line.strip():
            continue
        reply = answer(json.loads(line))
        if reply is not None:
            sys.stdout.write(json.dumps(reply) + "\n")
            sys.stdout.flush()
            if reply["type"] == "bye":
                return 0
    return 0


if __name__ == "__main__":
    sys.exit(main())
