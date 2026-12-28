"""The checker of a vendor coverage matrix in the shape of vespa_coverage.py.

COVERAGE.md is the only writer of its cells. A vendor coverage script owns what can be derived and checked:
  - the row set and its order: one row per concrete Method, Concept, AlterOperation and ExtensionItem class of
    model/generated/VecDSL.ecore (sorted by name within each root) and one per structural feature of each Method class;
  - the structural rules of every row: the grammar rule the model gives, a status among native, concealed, unsupported,
    not-applicable, a reference unless not-applicable, and every test name Class#method a method of org.ftn.vecDSL.tests/src;
  - the vendor's own rules (a function of the vendor script: the honest test column, the exercised-row rule, ...);
  - the footer, in the vendor's own wording (Footer below).
Without --check the footer is written and the rows are put in the model's order (when no rule fails); with --check nothing
is written and the exit status is 1 when a rule fails or the file is not as the script would write it.

Standard library only. Used by org.ftn.vecDSL/tools/<vendor>_coverage.py.
"""
from __future__ import annotations

import argparse
import re
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

ROOTS = ["Method", "Concept", "AlterOperation", "ExtensionItem"]
STATUSES = ("native", "concealed", "unsupported", "not-applicable")
XSI = "{http://www.w3.org/2001/XMLSchema-instance}type"
HEAD = "| construct | grammar rule | status | Python call | TypeScript call | Java call | reference | test name | notes |"
FIELDS = ("construct", "rule", "status", "py", "ts", "java", "ref", "test", "notes")
ECORE = Path("org.ftn.vecDSL/model/generated/VecDSL.ecore")


def matrix_path(workspace: Path, vendor: str) -> Path:
    return workspace / "org.ftn.vecDSL" / "src" / "org" / "ftn" / "vecDSL" / "generator" / vendor / "COVERAGE.md"


def inventory(ecore: Path) -> list[tuple[str, str]]:
    """(construct, grammar rule) of every row, in the order of the matrix (the order of vespa_coverage.py)."""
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


def tests(workspace: Path) -> set[str]:
    found = set()
    for source in (workspace / "org.ftn.vecDSL.tests" / "src").rglob("*.java"):
        text = source.read_text(encoding="utf-8")
        for method in re.findall(r"public\s+(?:Stream<DynamicTest>|void|Iterable<DynamicTest>|List<DynamicTest>)\s+(\w+)\s*\(", text):
            found.add(f"{source.stem}#{method}")
    return found


@dataclass
class Footer:
    """The vendor's footer wording, as its COVERAGE.md has it.

    style "counts": [N rows. ]Counts (rows): ...; classes alone: ...; method features: .... Rows marked "generation pending": P
        (anywhere in the notes).
        prefix: the "N rows. " opening; listed: the pending rows in parentheses after a count above 0; paid: the clause "Rows that need a paid
        plan: n." (rows whose notes say "paid plan").
    style "short" (Milvus, Weaviate): Counts: concealed c, native n, not-applicable a, unsupported u, rows N.
        classes: the line "Classes: ..."; part: the line "Rows with generation pending: n." (notes with "generation pending")."""
    style: str = "counts"
    prefix: bool = True
    listed: bool = True
    paid: bool = False
    classes: bool = False
    part: bool = False

    def lines(self, rows: list[dict]) -> list[str]:
        counts = {s: sum(1 for r in rows if r["status"] == s) for s in STATUSES}
        classes = {s: sum(1 for r in rows if r["status"] == s and " " in r["construct"]) for s in STATUSES}
        features = {s: counts[s] - classes[s] for s in STATUSES}
        if self.style == "short":
            order = sorted(STATUSES)
            out = ["Counts: " + ", ".join(f"{s} {counts[s]}" for s in order) + f", rows {len(rows)}."]
            if self.classes:
                out.append("Classes: " + ", ".join(f"{s} {classes[s]}" for s in order) + ".")
            if self.part:
                out.append(f"Rows with generation pending: {sum(1 for r in rows if 'generation pending' in r['notes'])}.")
            return out
        pending = [r["construct"] for r in rows if "generation pending" in r["notes"]]
        text = (f"{len(rows)} rows. " if self.prefix else "") + "Counts (rows): " \
            + ", ".join(f"{s} {counts[s]}" for s in STATUSES) + ", not mapped 0; classes alone: " \
            + ", ".join(f"{s} {classes[s]}" for s in STATUSES) + "; method features: " \
            + ", ".join(f"{s} {features[s]}" for s in STATUSES) + f". Rows marked \"generation pending\": {len(pending)}" \
            + (f" ({', '.join(pending)})" if self.listed and pending else "") + "."
        if self.paid:
            text += f" Rows that need a paid plan: {sum(1 for r in rows if 'paid plan' in r['notes'])}."
        return [text]

    def owns(self, line: str) -> bool:
        if self.style == "short":
            return bool(re.match(r"^(Counts: .*, rows \d+\.|Classes: .*\.|Rows with generation pending: \d+\.)$", line))
        return bool(re.match(r"^(\d+ rows\. )?Counts \(rows\): ", line))


Rules = Callable[[Path, list[dict]], list[str]]


def honest_problems(rows: list[dict], found: dict, order: tuple, claims: tuple, scope: Callable[[dict], bool],
                    none_text: str) -> list[str]:
    """The rule of test_columns.honest as a check on the cells: a native or concealed row in scope whose test column names
    one of claims names a test whose statements write the construct, else the first of order that does; a row whose test
    column is none_text is one that no test of order exercises."""
    import test_columns  # noqa: E402 (tools/coverage on sys.path through the vendor script)
    problems = []
    for row in rows:
        if not scope(row) or row["status"] not in ("native", "concealed"):
            continue
        key = row["construct"]
        if row["test"] == none_text:
            want = test_columns.honest(key, {"status": row["status"], "test": order[0]}, found, order, claims)["test"]
            if want != test_columns.NONE:
                problems.append(f"row {key}: test column says no test exercises it, but {want} does")
            continue
        want = test_columns.honest(key, {"status": row["status"], "test": row["test"]}, found, order, claims)["test"]
        if want != row["test"]:
            problems.append(f"row {key}: test {row['test']} does not exercise the construct; "
                            + ("no test exercises it" if want == test_columns.NONE else f"{want} does"))
    return problems


def render(workspace: Path, vendor: str, footer: Footer, rules: Rules | None,
           reference: bool = True) -> tuple[str, list[str], list[dict]]:
    """The file as the script writes it, the rule failures and the rows (dicts of FIELDS)."""
    matrix = matrix_path(workspace, vendor)
    text = matrix.read_text(encoding="utf-8").replace("\r\n", "\n")
    lines = text.split("\n")
    start = lines.index(HEAD)
    end = start + 2
    while end < len(lines) and lines[end].startswith("|"):
        end += 1
    given: dict[str, str] = {}
    problems: list[str] = []
    for line in lines[start + 2:end]:
        parts = cells(line)
        if len(parts) != len(FIELDS):
            problems.append(f"row {parts[0]}: {len(parts)} cells, the matrix has {len(FIELDS)}")
            continue
        if parts[0] in given:
            problems.append(f"row {parts[0]} written twice")
        given[parts[0]] = line
    wanted = inventory(workspace / ECORE)
    known_tests = tests(workspace)
    problems += [f"row {key} missing" for key, _ in wanted if key not in given]
    problems += [f"row {key} is not a construct of the model" for key in given if key not in dict(wanted)]
    ordered, rows = [], []
    for key, rule in wanted:
        if key not in given:
            continue
        row = dict(zip(FIELDS, cells(given[key])))
        if row["rule"] != rule:
            problems.append(f"row {key}: grammar rule {row['rule']}, the model says {rule}")
        if row["status"] not in STATUSES:
            problems.append(f"row {key}: status {row['status']!r}")
            continue
        if reference and not row["ref"] and row["status"] != "not-applicable":
            problems.append(f"row {key}: no reference")
        for name in [t.strip() for t in row["test"].split(";") if "#" in t]:
            if name.split(" ")[0] not in known_tests:
                problems.append(f"row {key}: test {name} not found in org.ftn.vecDSL.tests/src")
        ordered.append(given[key])
        rows.append(row)
    if rules is not None and not any(p.endswith(" missing") for p in problems):
        problems += rules(workspace, rows)
    rest = lines[end:]
    while rest and rest[0] == "":
        rest = rest[1:]
    while rest and footer.owns(rest[0]):
        rest = rest[1:]
    out = lines[:start + 2] + ordered + [""] + footer.lines(rows) + rest
    rendered = "\n".join(out)
    if not rendered.endswith("\n"):
        rendered += "\n"
    return rendered, problems, rows


def main(vendor: str, footer: Footer, rules: Rules | None, doc: str, argv: list[str] | None = None,
         script: str | None = None, reference: bool = True) -> int:
    name = f"{vendor}_coverage"
    parser = argparse.ArgumentParser(prog=f"{name}.py", description=(doc or name).strip().splitlines()[0])
    parser.add_argument("--check", action="store_true", help="write nothing; exit 1 on a rule failure or a stale file")
    parser.add_argument("--workspace", type=Path,
                        default=Path(script).resolve().parents[2] if script else Path.cwd())
    args = parser.parse_args(argv)
    matrix = matrix_path(args.workspace, vendor)
    current = matrix.read_bytes()
    rendered, problems, rows = render(args.workspace, vendor, footer, rules, reference)
    data = (rendered.replace("\n", "\r\n") if b"\r\n" in current else rendered).encode("utf-8")
    for problem in problems:
        print(f"{name}: {problem}")
    summary = footer.lines(rows)[0]
    if args.check:
        stale = data != current
        print(f"{name} --check: {'stale' if stale else 'up to date'}; {len(problems)} rule failures; {len(rows)} rows; "
              f"{summary[:160]}")
        return 1 if stale or problems else 0
    if problems:
        print(f"{name}: nothing written")
        return 1
    if data != current:
        matrix.write_bytes(data)
    print(f"{name}: {'written' if data != current else 'unchanged'}; {len(rows)} rows; {summary[:160]}")
    return 0
