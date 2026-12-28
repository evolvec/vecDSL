"""The Oracle AI Database coverage matrix (org.ftn.vecDSL/src/org/ftn/vecDSL/generator/oracledb/COVERAGE.md) against model/generated/VecDSL.ecore.

COVERAGE.md is the only writer of its cells. This script checks:
  - the structural rules of tools/coverage/matrix.py (row set and order of the model, grammar rule, status, a reference unless not-applicable, test names that exist);
  - a native or concealed row whose test column names a sample or the fragment test names the first of (its test, FULL, DEMO, OUTSIDE) whose statements write the construct; a row none of them exercises fails;
  - the footer (counts by status, classes alone and method features, pending rows) in the wording the matrix has.
Without --check the footer is written and the rows are put in the model's order; with --check nothing is written and the
exit status is 1 when a rule fails or the file is not as this script would write it (CI: ci/coverage-index.sh).

Usage (repository root): python org.ftn.vecDSL/tools/oracledb_coverage.py [--check] [--workspace DIR]
Standard library only.
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent / "coverage"))
import codecs
import os
import re
import tempfile

import ecore_inventory  # noqa: E402
import matrix  # noqa: E402
import sample_scan  # noqa: E402

DEMO = "OracledbGeneratorTest#generatesEveryHostLanguage"
FULL = "OracledbCoverageTest#generatesTheFullSampleInEveryLanguage"
OUTSIDE = "OracledbCoverageTest#generatesConstructsOutsideTheRunnableSample"
EVERY = "OracledbCoverageTest#everyClassHasAnOracledbMapping"
FOOTER = matrix.Footer()


def exercised(workspace):
    """Test name -> construct ids its statements visibly write: the full sample, the demo sample and the fragment statements."""
    grammar = sample_scan.Grammar(workspace / "org.ftn.vecDSL/src/org/ftn/vecDSL/VecDSL.xtext")
    classes, rows, _ = ecore_inventory.inventory(os.path.join(workspace, "org.ftn.vecDSL/model/generated/VecDSL.ecore"))
    groups = {root: list(rows[root]) for root in ecore_inventory.ROOTS}
    test = (workspace / "org.ftn.vecDSL.tests/src/org/ftn/vecDSL/tests/OracledbCoverageTest.java").read_text(encoding="utf-8")
    body = test[test.index("public void generatesConstructsOutsideTheRunnableSample"):]
    body = body[body.index("String.join(") + len("String.join("):body.index(".get(CASES)")]
    base = test[test.index("String BASE = String.join("):]
    base = base[base.index("String.join(") + len("String.join("):base.index("\"\");")]
    lines = [codecs.decode(literal, "unicode_escape") for literal in re.findall(r'"((?:[^"\\]|\\.)*)"', base)[1:]]
    lines += [codecs.decode(literal, "unicode_escape") for literal in re.findall(r'"((?:[^"\\]|\\.)*)"', body)[1:]]
    with tempfile.NamedTemporaryFile("w", suffix=".vecDSL", delete=False, encoding="utf-8") as handle:
        handle.write("\n".join(lines))
    samples = workspace / "org.ftn.vecDSL.tests/samples"
    found = {}
    for name, path in ((FULL, samples / "oracledb_full.vecDSL"), (DEMO, samples / "oracledb_demo.vecDSL"), (OUTSIDE, Path(handle.name))):
        found[name] = set(sample_scan.scan(grammar, path, groups["Method"], groups["Concept"], groups["AlterOperation"], groups["ExtensionItem"]))
    os.unlink(handle.name)
    return found


def rules(workspace: Path, rows: list[dict]) -> list[str]:
    found, problems = exercised(workspace), []
    for row in rows:
        if row["status"] not in ("native", "concealed") or row["test"] not in (FULL, DEMO, OUTSIDE):
            continue
        first = next((name for name in (row["test"], FULL, DEMO, OUTSIDE) if row["construct"] in found[name]), None)
        if first is None:
            problems.append(f"row {row['construct']}: no statement of its class in {row['test']} writes the construct")
        elif first != row["test"]:
            problems.append(f"row {row['construct']}: test {row['test']} does not write the construct; {first} does")
    return problems


if __name__ == "__main__":
    sys.exit(matrix.main("oracledb", FOOTER, rules, __doc__, sys.argv[1:], __file__))
