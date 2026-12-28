#!/usr/bin/env python3
"""The reset of a shared server between the TypeScript adapter's Execute cases: vdbc-tck/tcklib/servers.py,
run as it is, behind JSON Lines on standard input and output.

The TypeScript adapter (adapter.mjs) starts this helper once per run, with the Python of the runner's host option
`python=<interpreter>` (else VECDSL_TCK_PYTHON, else the repository's .venv-vdbc, else `python`), and sends one request
per line; every answer is one line:

  {"op": "is_server", "url": "..."}                   -> {"ok": true, "server": true}
  {"op": "inventory", "url": "..."}                   -> {"ok": true, "inventory": {kind: [names]}}
  {"op": "reset", "url": "...", "before": {...}}      -> {"ok": true, "dropped": ["collection products", ...]}

A failure is {"ok": false, "error": "<class>: <message>"}. The inventory and the reset are the Python adapter's own
(servers.inventory and servers.reset), so both hosts leave a shared Qdrant or PostgreSQL server as they found it in the
same way; credentials come from the variables servers.py reads (VECDSL_QDRANT_API_KEY, VECDSL_PGVECTOR_PASSWORD) and
are never written to an answer. The interpreter needs the vendor SDKs servers.py imports for the vendor (qdrant-client,
psycopg), which the Python adapter's venv has.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "vdbc-tck"))

from tcklib import servers  # noqa: E402 - after the path


def answer(request: dict[str, object]) -> dict[str, object]:
    op = request.get("op")
    url = str(request.get("url") or "")
    if op == "is_server":
        return {"ok": True, "server": servers.is_server(url)}
    if op == "inventory":
        return {"ok": True, "inventory": servers.inventory(url)}
    if op == "reset":
        before = request.get("before")
        return {"ok": True, "dropped": servers.reset(url, before if isinstance(before, dict) else {})}
    return {"ok": False, "error": f"unknown op {op!r}"}


def main() -> int:
    for line in sys.stdin:
        if not line.strip():
            continue
        try:
            reply = answer(json.loads(line))
        except Exception as error:  # noqa: BLE001 - every failure is an answer, never the end of the helper
            reply = {"ok": False, "error": f"{type(error).__name__}: {error}"}
        sys.stdout.write(json.dumps(reply) + "\n")
        sys.stdout.flush()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
