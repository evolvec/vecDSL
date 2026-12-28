#!/usr/bin/env python3
"""D32: fail when a TCK observation holds an introspection value that is not plain JSON data.

Reads the JSON Lines files a TCK run writes (run_tck.py --out, run<N>.jsonl and observed-<vendor>-<N>.jsonl) and
checks every statement result whose construct is an IR introspection statement (Describe, AwaitIndex, ListObjects):
no string in its value may be the text of an object (a Java toString such as "DescribeCollectionResp{...}" or
"Name@1b6d3586"), and a Describe or AwaitIndex value of a target whose runtime implements D32 (TARGETS) must carry
the canonical keys and a "vendor" member. Exit 1 on a finding, with one line per finding.

Usage:
  python vdbc-tck/tools/check_introspection_values.py <run.jsonl> [<run.jsonl> ...]
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path
from typing import Any, Iterator

INTROSPECTION = ("Method Describe", "Method AwaitIndex", "Method ListObjects")
OBJECT_TEXT = re.compile(r"^[A-Za-z_$][\w$.]*(\{.*\}|@[0-9a-f]+)$", re.S)
TARGETS = {"milvus": {"Method AwaitIndex": ("index", "field", "type", "metric", "params", "state"),
                      "Method Describe": ("collection",)}}
"""The targets whose runtimes implement D32 in all three hosts, and the canonical keys each construct must carry."""


def object_texts(value: Any, path: str = "") -> list[str]:
    if isinstance(value, str):
        return [path or "(value)"] if OBJECT_TEXT.match(value.strip()) else []
    if isinstance(value, dict):
        return [p for k, v in value.items() for p in object_texts(v, f"{path}.{k}" if path else str(k))]
    if isinstance(value, list):
        return [p for i, v in enumerate(value) for p in object_texts(v, f"{path}[{i}]")]
    return []


def statements(node: Any) -> Iterator[dict[str, Any]]:
    if isinstance(node, dict):
        if node.get("construct") in INTROSPECTION and "kind" in node:
            yield node
            return
        for item in node.values():
            yield from statements(item)
    elif isinstance(node, list):
        for item in node:
            yield from statements(item)


def check(path: Path) -> list[str]:
    findings = []
    for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        if not line.strip():
            continue
        record = json.loads(line)
        case = str(record.get("case", ""))
        target = case.rsplit("@", 1)[-1] if "@" in case else None
        for statement in statements(record):
            where = f"{path.name}:{number} {case} statement {statement.get('index')} ({statement.get('label')})"
            texts = object_texts(statement.get("value"))
            if texts:
                findings.append(f"{where}: the text of an object at {', '.join(texts[:4])}")
            keys = TARGETS.get(target or "", {}).get(statement["construct"])
            value = statement.get("value")
            if keys and statement.get("kind") == "VALUE" and value is not None:
                missing = [k for k in (*keys, "vendor") if not isinstance(value, dict) or k not in value]
                if missing:
                    findings.append(f"{where}: not a D32 value, missing {missing}")
    return findings


def main(argv: list[str]) -> int:
    if not argv:
        print(__doc__)
        return 2
    findings = [f for name in argv for f in check(Path(name))]
    for finding in findings:
        print(finding)
    print(f"check_introspection_values: {len(argv)} file(s), {len(findings)} finding(s)")
    return 1 if findings else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
