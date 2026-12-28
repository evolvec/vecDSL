"""The Pinecone coverage matrix (org.ftn.vecDSL/src/org/ftn/vecDSL/generator/pinecone/COVERAGE.md) against model/generated/VecDSL.ecore.

COVERAGE.md is the only writer of its cells. This script checks:
  - the structural rules of tools/coverage/matrix.py (row set and order of the model, grammar rule, status, a reference unless not-applicable, test names that exist);
  - the footer counts the rows whose notes say "paid plan";
  - the footer (counts by status, classes alone and method features, pending rows) in the wording the matrix has.
Without --check the footer is written and the rows are put in the model's order; with --check nothing is written and the
exit status is 1 when a rule fails or the file is not as this script would write it (CI: ci/coverage-index.sh).

Usage (repository root): python org.ftn.vecDSL/tools/pinecone_coverage.py [--check] [--workspace DIR]
Standard library only.
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent / "coverage"))
import matrix  # noqa: E402

FULL = "PineconeCoverageTest#generatesTheFullSampleInEveryLanguage"
OUTSIDE = "PineconeCoverageTest#generatesConstructsOutsideTheRunnableSample"
EVERY = "PineconeCoverageTest#everyClassHasAPineconeMapping"
DEMO = "PineconeGeneratorTest#generatesEveryHostLanguage"
FOOTER = matrix.Footer(prefix=False, listed=False, paid=True)


if __name__ == "__main__":
    sys.exit(matrix.main("pinecone", FOOTER, None, __doc__, sys.argv[1:], __file__))
