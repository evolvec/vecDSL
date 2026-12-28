"""Records a real stdio session with vecdsl-mcp at the wire level: the server runs as a child process and every
JSON-RPC line written to its standard input and read from its standard output is kept, in order, with the time it took.
No MCP library is used on the client side, so the transcript shows exactly what a client such as Claude Desktop sends
and receives.

    python vecdsl-mcp/tools/transcript.py OUT.jsonl [--protocol 2025-06-18] [-- server args...]

The session: initialize, notifications/initialized, tools/list, resources/list, prompts/list, resources/read of the
grammar reference, then one tools/call per tool (validate with an error, validate for a target, explain, capabilities,
generate, execute on DuckDB in memory) and a refused execute. Long strings in results are shortened in the written
transcript (the server's own bytes are counted in "bytes"); OUT.summary.txt has one line per exchange.
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Any

DEMO = (Path(__file__).resolve().parents[1] / "src" / "vecdsl_mcp" / "data" / "samples" / "duckdb_demo.vecDSL")


def _shorten(value: Any, limit: int = 400) -> Any:
    if isinstance(value, str) and len(value) > limit:
        return value[:limit] + f"... [{len(value) - limit} more characters]"
    if isinstance(value, list):
        return [_shorten(v, limit) for v in value[:40]] + ([f"... [{len(value) - 40} more items]"] if len(value) > 40 else [])
    if isinstance(value, dict):
        return {k: _shorten(v, limit) for k, v in value.items()}
    return value


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("out")
    parser.add_argument("--protocol", default="2025-06-18", help="protocolVersion the client offers")
    parser.add_argument("server_args", nargs="*")
    args = parser.parse_args(argv)
    env = dict(os.environ)
    env.setdefault("VECDSL_MCP_URL", "vecdsl:duckdb::memory:")
    command = [sys.executable, "-m", "vecdsl_mcp", *(args.server_args or ["--allow-write"])]
    process = subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                               env=env)
    assert process.stdin and process.stdout and process.stderr
    stderr: list[str] = []
    threading.Thread(target=lambda: stderr.extend(line.decode("utf-8", "replace") for line in process.stderr),
                     daemon=True).start()
    out = Path(args.out)
    records: list[dict[str, Any]] = []
    summary: list[str] = []
    started = time.monotonic()
    demo = DEMO.read_text(encoding="utf-8")
    next_id = 0

    def send(method: str, params: dict[str, Any] | None = None, notify: bool = False) -> dict[str, Any] | None:
        nonlocal next_id
        message: dict[str, Any] = {"jsonrpc": "2.0", "method": method}
        if params is not None:
            message["params"] = params
        if not notify:
            next_id += 1
            message["id"] = next_id
        line = json.dumps(message, separators=(",", ":"))
        t0 = time.monotonic()
        process.stdin.write(line.encode("utf-8") + b"\n")  # type: ignore[union-attr]
        process.stdin.flush()  # type: ignore[union-attr]
        records.append({"t": round(t0 - started, 3), "dir": "client->server", "bytes": len(line) + 1,
                        "message": _shorten(message)})
        if notify:
            summary.append(f"{t0 - started:8.3f}s  -> {method} (notification)")
            return None
        while True:
            raw = process.stdout.readline()  # type: ignore[union-attr]
            if not raw:
                raise SystemExit(f"the server closed its output; stderr:\n{''.join(stderr)}")
            answer = json.loads(raw)
            t1 = time.monotonic()
            records.append({"t": round(t1 - started, 3), "dir": "server->client", "bytes": len(raw),
                            "message": _shorten(answer)})
            if answer.get("id") == message["id"]:
                result = answer.get("result") or {}
                flag = " isError" if result.get("isError") else ""
                code = ((result.get("structuredContent") or {}).get("error") or {}).get("code", "")
                summary.append(f"{t0 - started:8.3f}s  -> {method}{' ' + params.get('name', '') if params else ''}"
                               f"  <- {len(raw)} bytes in {(t1 - t0) * 1000:.0f} ms{flag} {code}".rstrip())
                return answer

    init = send("initialize", {"protocolVersion": args.protocol, "capabilities": {},
                               "clientInfo": {"name": "vecdsl-transcript", "version": "0.1.0"}})
    send("notifications/initialized", notify=True)
    send("tools/list", {})
    send("resources/list", {})
    send("prompts/list", {})
    send("resources/read", {"uri": "vecdsl://spec/grammar-reference"})
    send("prompts/get", {"name": "write_vecdsl_program", "arguments": {"target": "duckdb",
                                                                      "task": "find books similar to a vector"}})
    calls = [
        ("vecdsl_validate", {"program": "script broken\nx: drop\n"}),
        ("vecdsl_validate", {"program": demo, "target": "duckdb"}),
        ("vecdsl_explain", {"program": demo, "statement": "similar"}),
        ("vecdsl_capabilities", {"target": "duckdb", "eClass": "VectorSearch", "status": ["unsupported"]}),
        ("vecdsl_generate", {"program": demo, "target": "duckdb", "host": "python"}),
        ("vecdsl_generate", {"program": demo, "target": "qdrant", "host": "python"}),
        ("vecdsl_execute", {"program": demo}),
        ("vecdsl_execute", {"program": demo + '\ntypos: search in products top 3 query text "databse" fields [title] '
                                              'fuzziness "1" output [title]\n', "statement": "typos"}),
    ]
    answers = [send("tools/call", {"name": name, "arguments": arguments}) for name, arguments in calls]
    process.stdin.close()
    process.wait(timeout=60)
    with out.open("w", encoding="utf-8") as handle:
        for record in records:
            handle.write(json.dumps(record, ensure_ascii=False) + "\n")
    similar = next(s for s in answers[6]["result"]["structuredContent"]["statements"]  # type: ignore[index]
                   if s["label"] == "similar")
    summary.append(f"server: {init['result']['serverInfo']} protocol {init['result']['protocolVersion']}")  # type: ignore[index]
    summary.append("similar: " + ", ".join(f"{h['key']} {h['score']:.6f}" for h in similar["rows"]))
    summary.append(f"exit status {process.returncode}; server stderr lines: {len(stderr)}")
    out.with_suffix(".summary.txt").write_text("\n".join(summary) + "\n", encoding="utf-8")
    out.with_suffix(".stderr.txt").write_text("".join(stderr), encoding="utf-8")
    print("\n".join(summary))
    return 0 if process.returncode == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
