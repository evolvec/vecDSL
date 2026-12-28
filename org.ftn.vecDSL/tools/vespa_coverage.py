#!/usr/bin/env python3
"""The Vespa coverage matrix (org.ftn.vecDSL/src/org/ftn/vecDSL/generator/vespa/COVERAGE.md) against model/generated/VecDSL.ecore.
The rows of COVERAGE.md are the source of their cells, and this script owns what can be derived and checked:
  - the row set and its order: one row per concrete Method, Concept, AlterOperation and ExtensionItem class of the ecore model
    (sorted by name within each root) and one per structural feature of each Method class;
  - every cell rule: a status among native, concealed, unsupported, not-applicable; a reference unless not-applicable; a test
    name Class#method whose method exists in org.ftn.vecDSL.tests/src;
  - the footer: the row count, the counts by status, and the pending rows (the notes say "generation pending" or
    "mapping yet").
Without --check the footer is written and the rows are put in the model's order; with --check nothing is written and the exit
status is 1 when a rule fails or the file is not as this script would write it (CI: ci/coverage-index.sh).

Usage (repository root): python org.ftn.vecDSL/tools/vespa_coverage.py [--check] [--workspace DIR]
Standard library only.
"""
from __future__ import annotations

import argparse
import re
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

ROOTS = ["Method", "Concept", "AlterOperation", "ExtensionItem"]
STATUSES = ("native", "concealed", "unsupported", "not-applicable")
XSI = "{http://www.w3.org/2001/XMLSchema-instance}type"
HEAD = "| construct | grammar rule | status | Python call | TypeScript call | Java call | reference | test name | notes |"


def inventory(ecore: Path) -> list[tuple[str, str]]:
    """(construct, grammar rule) of every row, in the order of the matrix."""
    classes = {}
    for node in ET.parse(ecore).getroot().iter("eClassifiers"):
        if node.get(XSI) != "ecore:EClass":
            continue
        classes[node.get("name")] = {
            "supers": [s.split("//")[-1] for s in (node.get("eSuperTypes") or "").split()],
            "abstract": node.get("abstract") == "true", "interface": node.get("interface") == "true",
            "features": [f.get("name") for f in node.findall("eStructuralFeatures")]}

    def ancestors(name: str) -> list[str]:
        seen, todo = [], [name]
        while todo:
            for parent in classes[todo.pop(0)]["supers"]:
                if parent not in seen:
                    seen.append(parent)
                    todo.append(parent)
        return seen

    rows: dict[str, list[str]] = {root: [] for root in ROOTS}
    for name, entry in classes.items():
        if entry["abstract"] or entry["interface"] or name in ROOTS:
            continue
        for root in ROOTS:
            if root in ancestors(name):
                rows[root].append(name)
    parents = {parent for entry in classes.values() for parent in entry["supers"]}
    result = [(f"{root} {name}", name) for root in ROOTS for name in sorted(rows[root]) if name not in parents]
    for method in sorted(rows["Method"]):
        if method in parents:
            continue
        features: list[str] = []
        for owner in list(reversed(ancestors(method))) + [method]:
            for feature in classes[owner]["features"]:
                if feature not in features:
                    features.append(feature)
        result += [(f"{method}.{feature}", method) for feature in features]
    return result


def cells(line: str) -> list[str]:
    return [part.strip().replace("\\|", "|") for part in re.split(r"(?<!\\)\|", line.strip()[1:-1])]


def pending(notes: str) -> bool:
    return "generation pending" in notes or "mapping yet" in notes


def tests(workspace: Path) -> set[str]:
    found = set()
    for source in (workspace / "org.ftn.vecDSL.tests" / "src").rglob("*.java"):
        text = source.read_text(encoding="utf-8")
        for method in re.findall(r"public\s+(?:Stream<DynamicTest>|void|Iterable<DynamicTest>|List<DynamicTest>)\s+(\w+)\s*\(", text):
            found.add(f"{source.stem}#{method}")
    return found


def render(workspace: Path, matrix: Path) -> tuple[str, list[str]]:
    """The file as this script writes it, and the rule failures."""
    text = matrix.read_text(encoding="utf-8").replace("\r\n", "\n")
    lines = text.split("\n")
    start = lines.index(HEAD)
    end = start + 2
    while end < len(lines) and lines[end].startswith("|"):
        end += 1
    given = {cells(line)[0]: line for line in lines[start + 2:end]}
    wanted = inventory(workspace / "org.ftn.vecDSL" / "model" / "generated" / "VecDSL.ecore")
    known_tests = tests(workspace)
    problems = [f"row {key} missing" for key, _ in wanted if key not in given]
    problems += [f"row {key} is not a construct of the model" for key in given if key not in dict(wanted)]
    ordered, counts, classes, features, pending_rows = [], {s: 0 for s in STATUSES}, {s: 0 for s in STATUSES}, \
        {s: 0 for s in STATUSES}, []
    for key, rule in wanted:
        if key not in given:
            continue
        line = given[key]
        construct, grammar, status, _, _, _, reference, test, notes = cells(line)
        if grammar != rule:
            problems.append(f"row {key}: grammar rule {grammar}, the model says {rule}")
        if status not in STATUSES:
            problems.append(f"row {key}: status {status!r}")
            continue
        if not reference and status != "not-applicable":
            problems.append(f"row {key}: no reference")
        for name in [t.strip() for t in test.split(";") if "#" in t]:
            if name.split(" ")[0] not in known_tests:
                problems.append(f"row {key}: test {name} not found in org.ftn.vecDSL.tests/src")
        counts[status] += 1
        (classes if " " in key else features)[status] += 1
        if pending(notes):
            pending_rows.append(key)
        ordered.append(line)
    footer = (f"{len(ordered)} rows. Counts (rows): " + ", ".join(f"{s} {counts[s]}" for s in STATUSES)
              + ", not mapped 0; classes alone: " + ", ".join(f"{s} {classes[s]}" for s in STATUSES)
              + "; method features: " + ", ".join(f"{s} {features[s]}" for s in STATUSES)
              + ". Pending rows (the notes say \"generation pending\" or \"mapping yet\"): "
              + f"{len(pending_rows)}" + (f" ({', '.join(pending_rows)})" if pending_rows else "")
              + ". Written by org.ftn.vecDSL/tools/vespa_coverage.py.")
    rest = lines[end:]
    while rest and rest[0] == "":
        rest = rest[1:]
    if rest and re.match(r"^\d+ rows\. Counts \(rows\):", rest[0]):
        rest = rest[1:]
    out = lines[:start + 2] + ordered + ["", footer] + rest
    rendered = "\n".join(out)
    if not rendered.endswith("\n"):
        rendered += "\n"
    return rendered, problems


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--check", action="store_true", help="write nothing; exit 1 on a rule failure or a stale file")
    parser.add_argument("--workspace", type=Path, default=Path(__file__).resolve().parents[2])
    args = parser.parse_args(argv)
    matrix = args.workspace / "org.ftn.vecDSL" / "src" / "org" / "ftn" / "vecDSL" / "generator" / "vespa" / "COVERAGE.md"
    current = matrix.read_bytes()
    rendered, problems = render(args.workspace, matrix)
    data = (rendered.replace("\n", "\r\n") if b"\r\n" in current else rendered).encode("utf-8")
    for problem in problems:
        print(f"vespa_coverage: {problem}")
    footer = [line for line in rendered.split("\n") if re.match(r"^\d+ rows\. Counts", line)][0]
    if args.check:
        stale = data != current
        print(f"vespa_coverage --check: {'stale' if stale else 'up to date'}; {len(problems)} rule failures; {footer[:160]}")
        return 1 if stale or problems else 0
    if problems:
        print("vespa_coverage: nothing written")
        return 1
    if data != current:
        matrix.write_bytes(data)
    print(f"vespa_coverage: {'written' if data != current else 'unchanged'}; {footer[:160]}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
