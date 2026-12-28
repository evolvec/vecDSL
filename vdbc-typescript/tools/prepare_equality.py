#!/usr/bin/env python3
"""Python-TypeScript prepare equality: the 28 samples of org.ftn.vecDSL.tests/samples, each prepared for the
14 targets (its targets line rewritten to the target, as the TCK's T-PROV-1 does) by the Python core and by the
TypeScript core, compared field by field: the outcome (prepared or rejected with its code), the diagnostics (severity,
code, detail, source, message, statement, construct, IR path, range, coverage row), the IR hash, the statements (label,
construct, kind, parameters, findings, provenance with IR path, status, pending, reason and range), the parameters, the
VC003 refusals and the report's verdict.

Two fields are compared by their host-neutral part, and the report says so: the message of the VI000 finding of a
program whose module the generator cannot produce names the host's module ("the Python module", "the TypeScript
module"), and the VC003 refusals come from each host's generated module (PROTOCOL.md, section 7: a host printer may
refuse what another host's printer writes).

Usage, from the repository root, with the Python core installed (pip install -e vdbc-python/core), the TypeScript core
built (npm ci && npm run build in vdbc-typescript/core) and VECDSL_CLI_JAR set:

  python vdbc-typescript/tools/prepare_equality.py [--out <report.json>]

Prints one line per difference and the counts; exit status 0 when every difference is an explained one.
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import Any

ROOT = Path.cwd()
TARGETS_LINE = re.compile(r"^targets\s*\[([^\]]*)\]\s*$")


def with_targets(text: str, target: str) -> str:
    lines = text.splitlines(keepends=True)
    for i, line in enumerate(lines):
        body = line.rstrip("\r\n")
        if TARGETS_LINE.match(body.strip()):
            lines[i] = f"targets [ {target} ]" + line[len(body):]
            return "".join(lines)
    return text


def norm(value: Any) -> Any:
    """JSON numbers as the TypeScript side sees them: an integral float is the integer."""
    if isinstance(value, float) and value.is_integer():
        return int(value)
    if isinstance(value, list):
        return [norm(v) for v in value]
    if isinstance(value, tuple):
        return [norm(v) for v in value]
    if isinstance(value, dict):
        return {k: norm(v) for k, v in value.items()}
    return value


def python_dump(cache: str) -> list[dict[str, Any]]:
    from vecdsl import vdbc
    from vecdsl import _coverage
    vdbc._apply_core_options(None, {"cache.dir": cache})

    def rng(r: Any) -> Any:
        return None if r is None else [r.offset, r.length, r.line, r.column, r.end_line, r.end_column]

    def diag(d: Any) -> dict[str, Any]:
        return {"severity": d.severity.value, "code": d.code, "detail": d.detail, "source": d.source, "message": d.message,
                "statement": d.statement_index, "label": d.statement_label, "construct": d.construct,
                "irPath": d.ir_path, "range": rng(d.range),
                "coverage": None if d.coverage is None else [d.coverage.construct, d.coverage.status.value,
                                                             d.coverage.index_sha256]}

    records = []
    folder = ROOT / "org.ftn.vecDSL.tests" / "samples"
    for path in sorted(folder.glob("*.vecDSL")):
        text = path.read_text(encoding="utf-8")
        for target in _coverage.vendors():
            record: dict[str, Any] = {"sample": path.stem, "target": target}
            try:
                prepared = vdbc._core_connection(target).prepare(with_targets(text, target))
            except vdbc.Error as error:
                record.update(outcome="rejected", code=error.code, diagnostics=[diag(d) for d in error.diagnostics])
            else:
                record.update(
                    outcome="prepared", irHash=prepared._ir_hash(), diagnostics=[diag(d) for d in prepared.diagnostics()],
                    statements=[{"index": s.index, "label": s.label, "construct": s.construct, "kind": s.kind.value,
                                 "parameters": list(s.parameters), "findings": [[d.code, d.detail] for d in s.findings],
                                 "provenance": [[p.construct, p.ir_path, p.status.value, p.pending.value, p.reason,
                                                 bool(p._generation_pending), rng(p.range)] for p in s.provenance]}
                                for s in prepared.statements()],
                    parameters=[[p.name, p.type.value, p.has_default, p.default] for p in prepared.parameters()],
                    refusals=[[d.statement_index, d.detail, d.message] for d in prepared.diagnostics() if d.code == "VC003"],
                    report=prepared.report().runnable)
            records.append(norm(json.loads(json.dumps(record))))
    return records


HOST_MODULE = re.compile(r"the (Python|TypeScript) module")


def host_neutral(diagnostics: list[dict[str, Any]]) -> list[dict[str, Any]]:
    out = []
    for d in diagnostics:
        d = dict(d)
        if d["code"] == "VI000":
            d["message"] = HOST_MODULE.sub("the <host> module", d["message"])
        if d["code"] == "VC003":
            continue
        out.append(d)
    return out


FIELDS = ("outcome", "code", "irHash", "diagnostics", "statements", "parameters", "refusals", "report")


def compare(py: dict[str, Any], ts: dict[str, Any]) -> list[tuple[str, str]]:
    """(field, kind) per difference; kind 'explained' for a host-specific part, 'unexplained' otherwise."""
    found = []
    for field in FIELDS:
        a, b = py.get(field), ts.get(field)
        if a == b:
            continue
        if field == "diagnostics" and host_neutral(a or []) == host_neutral(b or []):
            found.append((field, "explained"))
            continue
        if field == "refusals":
            found.append((field, "explained"))
            continue
        if field == "statements":
            strip = lambda ss: [{**s, "findings": [f for f in s["findings"] if f[0] != "VC003"]} for s in ss or []]
            if strip(a) == strip(b):
                found.append((field, "explained"))
                continue
        if field == "report" and py.get("refusals") != ts.get("refusals"):
            found.append((field, "explained"))
            continue
        found.append((field, "unexplained"))
    return found


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--out", type=Path, default=None)
    args = parser.parse_args()
    started = time.monotonic()
    with tempfile.TemporaryDirectory(prefix="vdbc-equality-py-") as cache:
        python = python_dump(cache)
    with tempfile.TemporaryDirectory(prefix="vdbc-equality-ts-") as cache:
        env = {**__import__("os").environ, "XDG_CACHE_HOME": cache, "LOCALAPPDATA": cache}
        done = subprocess.run(["node", "vdbc-typescript/tools/equality_dump.mjs"], cwd=ROOT, capture_output=True,
                              text=True, encoding="utf-8", env=env)
    if done.returncode != 0:
        print(done.stderr[-2000:], file=sys.stderr)
        return 2
    typescript = [norm(json.loads(line)) for line in done.stdout.splitlines() if line.strip()]
    # an equality of two refusals to start would be vacuous: every pair must have reached the toolchain on both sides
    lost = [r for r in python + typescript if r.get("outcome") == "rejected" and r.get("code") == "VI000"]
    if lost:
        print(f"{len(lost)} preparations failed with VI000 (toolchain not reached): {lost[0]['diagnostics'][:1]}",
              file=sys.stderr)
        return 2
    by_key = {(r["sample"], r["target"]): r for r in typescript}
    pairs = 0
    equal = 0
    per_field: dict[str, dict[str, int]] = {f: {"equal": 0, "explained": 0, "unexplained": 0} for f in FIELDS}
    rows = []
    for record in python:
        key = (record["sample"], record["target"])
        other = by_key.get(key)
        pairs += 1
        if other is None:
            rows.append({"sample": key[0], "target": key[1], "differences": [["missing", "unexplained"]]})
            continue
        differences = compare(record, other)
        kinds = {f: k for f, k in differences}
        for field in FIELDS:
            per_field[field][kinds.get(field, "equal")] += 1
        if not differences:
            equal += 1
        else:
            detail = {f: {"python": record.get(f), "typescript": other.get(f)} for f, k in differences if f == "refusals"}
            rows.append({"sample": key[0], "target": key[1], "differences": [list(d) for d in differences],
                         "detail": detail})
            print(f"{key[0]}@{key[1]}: " + ", ".join(f"{f} ({k})" for f, k in differences))
    outcomes = {"prepared": sum(1 for r in python if r["outcome"] == "prepared"),
                "rejected": sum(1 for r in python if r["outcome"] == "rejected")}
    unexplained = sum(1 for r in rows for _f, k in r["differences"] if k == "unexplained")
    summary = {"pairs": pairs, "equal": equal, "withExplainedDifferences": len(rows) - sum(
        1 for r in rows if any(k == "unexplained" for _f, k in r["differences"])),
               "withUnexplainedDifferences": sum(1 for r in rows if any(k == "unexplained" for _f, k in r["differences"])),
               "outcomes": outcomes, "perField": per_field, "seconds": round(time.monotonic() - started, 1)}
    print(json.dumps(summary, indent=1))
    if args.out:
        args.out.write_text(json.dumps({"summary": summary, "differences": rows}, indent=1, ensure_ascii=False) + "\n",
                            encoding="utf-8")
    return 0 if unexplained == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
