#!/usr/bin/env python3
"""D34 migration: move the exceptions the committed recordings carry into vdbc-tck/volatility.json.

Before D34 a recording relaxed its own comparison: `random` (a note, rule 7), `scoreVolatile` and `volatileCut` (D28,
by hand), `tieAtCut` (D27, by `record_results.py --repeat`), and "<volatile>" as the value of a key the server assigns
or moves (rule 8). This script removes exactly those from every `expected/<sample>/<target>/results.json` and nothing
else: a mark key, and a key whose value is "<volatile>". It first proves that the model covers each one (a statement
rule for a D27 or D28 mark, a random rule that selects the statement's IR node for `random`, a describe rule that
ignores the key or reduces its element for "<volatile>") and stops without writing anything when one is not covered.
The files are written in the kit's file form (tcklib.common.dump), which every committed recording already has, so
the diff of a file is the removed marks only. Idempotent.

  python vdbc-tck/tools/migrate_volatility.py --check     # report, write nothing; exit 1 if a file would change
  python vdbc-tck/tools/migrate_volatility.py             # migrate; exit 2 (nothing written) if a mark is not covered
"""

from __future__ import annotations

import argparse
import copy
import sys
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from tcklib import volatility  # noqa: E402
from tcklib.common import dump, load_json  # noqa: E402

COVERING = {"scoreVolatile": ("multiset", "multisetAtCut"), "volatileCut": ("multisetAtCut",), "tieAtCut": ("tieAtCut",)}


def _strip_value(value: Any, removed: list[str], where: str) -> Any:
    if isinstance(value, dict):
        out = {}
        for key, sub in value.items():
            if sub == volatility.VOLATILE_TEXT:
                removed.append(f"{where}.{key}")
                continue
            out[key] = _strip_value(sub, removed, f"{where}.{key}")
        return out
    if isinstance(value, list):
        if volatility.VOLATILE_TEXT in value:
            raise SystemExit(f"migrate_volatility.py: {where} holds {volatility.VOLATILE_TEXT!r} as a list item; "
                             "BY HAND")
        return [_strip_value(v, removed, f"{where}[]") for v in value]
    return value


def migrate_document(document: dict[str, Any], model: volatility.Model,
                     methods: list[dict[str, Any]] | None) -> tuple[dict[str, Any], list[str], list[str]]:
    """(the migrated document, what was removed, what the model does not cover)."""
    new = copy.deepcopy(document)
    target, sample = new.get("target"), new.get("sample")
    removed: list[str] = []
    uncovered: list[str] = []

    def entry(statement: dict[str, Any], where: str, node: dict[str, Any] | None, top: bool) -> None:
        for mark in volatility.MARKS:
            if mark not in statement:
                continue
            removed.append(f"{where}: {mark}")
            if mark == "random":
                if model.random_rule(target, node) is None:
                    uncovered.append(f"{where}: random, but no random rule selects {(node or {}).get('$type')} on {target}")
            else:
                rule = model.statement_rule(target, sample, statement.get("index"), statement.get("label")) if top else None
                if rule is None or rule["compare"] not in COVERING[mark]:
                    uncovered.append(f"{where}: {mark}, but no statement rule {COVERING[mark]} names it")
            del statement[mark]
        if "value" in statement:
            before = len(removed)
            statement["value"] = _strip_value(statement["value"], removed, f"{where}: value")
            construct = statement.get("construct")
            for item in removed[before:]:
                key = item.rsplit(".", 1)[-1]
                rules = model.describe_rules(target, construct)
                ignored = any(key in r["ignore"] or any(key in names for names in (r.get("ignoreBeside") or {}).values())
                              for r in rules)
                reduced = key == "statistics" and any(r.get("keepOnly") for r in rules)
                if not (ignored or reduced):
                    uncovered.append(f"{item}: no describe rule of {target} {construct} ignores {key}")
        children = []
        if node:
            found = node.get("queries") if node.get("$type") == "BatchQuery" else node.get("methods")
            children = found if isinstance(found, list) else []
        for number, child in enumerate(statement.get("results") or []):
            if isinstance(child, dict):
                child_node = children[number] if number < len(children) and isinstance(children[number], dict) else None
                entry(child, f"{where}, item {number}", child_node, False)

    for statement in new.get("statements") or []:
        index = statement.get("index")
        node = methods[index] if methods and isinstance(index, int) and 0 <= index < len(methods) else None
        entry(statement, f"{sample}/{target} statement {index} ({statement.get('label')})", node, True)
    return new, removed, uncovered


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--check", action="store_true", help="report what would change and write nothing")
    parser.add_argument("--expected", type=Path, default=volatility.EXPECTED)
    parser.add_argument("--model", type=Path, default=volatility.MODEL)
    args = parser.parse_args(argv)
    model = volatility.load(args.model)
    pending: list[tuple[Path, dict[str, Any]]] = []
    removed_all: list[str] = []
    uncovered_all: list[str] = []
    files = sorted(args.expected.glob("*/*/results.json"))
    for path in files:
        document = load_json(path)
        new, removed, uncovered = migrate_document(document, model, volatility.methods_of(document.get("sample")))
        removed_all += removed
        uncovered_all += uncovered
        if removed:
            pending.append((path, new))
    marks = sum(1 for r in removed_all if not r.split(": ")[-1].startswith("value"))
    print(f"migrate_volatility: {len(files)} recordings, {len(pending)} to change: {marks} marks and "
          f"{len(removed_all) - marks} \"<volatile>\" keys; {len(uncovered_all)} not covered by vdbc-tck/volatility.json")
    for line in removed_all:
        print(f"  remove {line}")
    for line in uncovered_all:
        print(f"  NOT COVERED {line}")
    if uncovered_all:
        print("migrate_volatility: STOP, nothing written (add the rules to vdbc-tck/volatility.json first)")
        return 2
    if args.check:
        return 1 if pending else 0
    for path, new in pending:
        with path.open("w", encoding="utf-8", newline="\n") as handle:
            handle.write(dump(new))
    left = [p for p in files if volatility.recording_problems(load_json(p))]
    print(f"migrate_volatility: {len(pending)} files written; recordings with an exception of their own: {len(left)}")
    return 0 if not left else 3


if __name__ == "__main__":
    raise SystemExit(main())
