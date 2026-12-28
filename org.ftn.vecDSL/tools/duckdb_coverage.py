"""The DuckDB coverage matrix (org.ftn.vecDSL/src/org/ftn/vecDSL/generator/duckdb/COVERAGE.md) against model/generated/VecDSL.ecore.

COVERAGE.md is the only writer of its cells. This script checks:
  - the structural rules of tools/coverage/matrix.py (row set and order of the model, grammar rule, status, a reference unless not-applicable, test names that exist);
  - the honest test column of test_columns.honest (scope: class rows and Method rows);
  - a row of OPTION_ROWS that no statement exercises names OPTIONS;
  - the footer (counts by status, classes alone and method features, pending rows) in the wording the matrix has.
Without --check the footer is written and the rows are put in the model's order; with --check nothing is written and the
exit status is 1 when a rule fails or the file is not as this script would write it (CI: ci/coverage-index.sh).

Usage (repository root): python org.ftn.vecDSL/tools/duckdb_coverage.py [--check] [--workspace DIR]
Standard library only.
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent / "coverage"))
import matrix  # noqa: E402
import test_columns  # noqa: E402

OPTIONS = "DuckdbCoverageTest#generatesEveryOptionOnItsStatementClass"
DEMO = "DuckdbGeneratorTest#generatesEveryHostLanguage"
FULL = "DuckdbCoverageTest#generatesTheFullSampleInEveryLanguage"
OUTSIDE = "DuckdbCoverageTest#generatesConstructsOutsideTheRunnableSample"
EVERY = "DuckdbCoverageTest#everyClassHasDuckdbMapping"
OPTION_ROWS = {"BulkImport.namespace", "BulkImport.tenant", "BulkImport.parallelism", "BulkImport.async", "Compact.targetSegments", "Compact.async", "Count.consistency", "Delete.namespace", "Delete.writeConsistency", "DistanceMatrix.namespace", "DistanceMatrix.tenant", "DistanceMatrix.consistency", "GetById.namespace", "GetById.withVectors", "GetById.consistency", "HybridSearch.offset", "HybridSearch.tenant", "HybridSearch.consistency", "HybridSearch.scoreForm", "HybridSearch.withVectors", "HybridSearch.excluded", "HybridSearch.params", "HybridSearch.namespace", "Insert.namespace", "Insert.recordCountHint", "Insert.writeConsistency", "KeywordSearch.textQueryType", "KeywordSearch.offset", "KeywordSearch.tenant", "KeywordSearch.consistency", "KeywordSearch.scoreForm", "KeywordSearch.bounds", "KeywordSearch.withVectors", "KeywordSearch.excluded", "KeywordSearch.params", "KeywordSearch.namespace", "RecommendSearch.offset", "RecommendSearch.tenant", "RecommendSearch.consistency", "RecommendSearch.scoreForm", "RecommendSearch.bounds", "RecommendSearch.withVectors", "RecommendSearch.excluded", "RecommendSearch.params", "RecommendSearch.namespace", "RefreshExternal.async", "Restore.async", "Sample.namespace", "Sample.tenant", "Sample.consistency", "Scroll.withVectors", "Scroll.namespace", "Scroll.tenant", "Scroll.consistency", "Snapshot.description", "Update.namespace", "Update.tenant", "Update.writeConsistency", "Upsert.tenant", "Upsert.recordCountHint", "Upsert.writeConsistency", "VectorSearch.metric", "VectorSearch.namespace", "VectorSearch.consistency"}
FOOTER = matrix.Footer()


def rules(workspace: Path, rows: list[dict]) -> list[str]:
    found = test_columns.exercising(workspace, "duckdb", "DuckdbCoverageTest", FULL, DEMO, OUTSIDE)
    options = [row for row in rows if row["construct"] in OPTION_ROWS and row["test"] == OPTIONS]
    problems = matrix.honest_problems([row for row in rows if row not in options], found, (FULL, DEMO, OUTSIDE),
                                      (FULL, DEMO, OUTSIDE, EVERY), lambda row: " " not in row["construct"] or row["construct"].startswith("Method "), test_columns.NONE)
    for row in options:
        want = test_columns.honest(row["construct"], {"status": row["status"], "test": FULL}, found,
                                   (FULL, DEMO, OUTSIDE), (FULL, DEMO, OUTSIDE))["test"]
        if row["status"] in ("native", "concealed") and want != test_columns.NONE:
            problems.append(f"row {row['construct']}: test {OPTIONS}, but {want} exercises it")
    return problems


if __name__ == "__main__":
    sys.exit(matrix.main("duckdb", FOOTER, rules, __doc__, sys.argv[1:], __file__))
