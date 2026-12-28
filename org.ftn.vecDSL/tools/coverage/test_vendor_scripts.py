"""Tests of the vendor coverage scripts of org.ftn.vecDSL/tools.

  python org.ftn.vecDSL/tools/coverage/test_vendor_scripts.py      (repository root; standard library only)

1. Every vendor of ci/expected.env VENDORS has org.ftn.vecDSL/tools/<vendor>_coverage.py and its --check passes on the
   repository (on the base, 06948eb, ten of these fail and two scripts are missing).
2. On a copy of the inputs, a broken cell, a missing row, a stale footer, a test name that does not exist and a test
   column the statements contradict each fail --check, and the write mode puts the footer back.
"""
from __future__ import annotations

import os
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
TOOLS = ROOT / "org.ftn.vecDSL" / "tools"
CONVERTED = ("chroma", "duckdb", "elasticsearch", "lancedb", "milvus", "mongodb", "opensearch", "oracledb", "pgvector",
             "pinecone", "qdrant", "weaviate")
HONEST = {"elasticsearch": "ElasticsearchCoverageTest", "mongodb": "MongodbCoverageTest", "opensearch": "OpenSearchCoverageTest",
          "qdrant": "QdrantCoverageTest", "oracledb": "OracledbCoverageTest"}


def _writable(function, path, _info):
    """rmtree's error handler: a read-only file is made writable and removed again (Windows)."""
    os.chmod(path, stat.S_IWRITE)
    function(path)


def vendors() -> list[str]:
    text = (ROOT / "ci" / "expected.env").read_text(encoding="utf-8")
    match = re.search(r'^VENDORS="?([^"\n]*)"?', text, re.M)
    return match.group(1).split() if match else []


def run(vendor: str, workspace: Path, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, "-I", str(TOOLS / f"{vendor}_coverage.py"), "--workspace", str(workspace), *args],
                          capture_output=True, text=True, encoding="utf-8")


def matrix(workspace: Path, vendor: str) -> Path:
    return workspace / "org.ftn.vecDSL" / "src" / "org" / "ftn" / "vecDSL" / "generator" / vendor / "COVERAGE.md"


class Repository(unittest.TestCase):
    def test_every_vendor_has_a_script(self):
        listed = vendors()
        self.assertEqual(len(listed), 14, listed)
        self.assertEqual([v for v in listed if not (TOOLS / f"{v}_coverage.py").is_file()], [])


def _check_test(vendor):
    def test(self):
        result = run(vendor, ROOT, "--check")
        self.assertEqual(result.returncode, 0, result.stdout[-3000:] + result.stderr[-3000:])
        self.assertIn("up to date", result.stdout)
    return test


for _vendor in sorted(set(CONVERTED) | {"redis", "vespa"}):
    setattr(Repository, f"test_{_vendor}_check_passes", _check_test(_vendor))


class Copy(unittest.TestCase):
    """--check on a copy of the inputs: the model, the grammar, the tests' sources and samples, and the matrices."""

    @classmethod
    def setUpClass(cls):
        cls.scratch = tempfile.TemporaryDirectory()
        cls.base = Path(cls.scratch.name) / "base"
        for part in ("org.ftn.vecDSL/model/generated/VecDSL.ecore", "org.ftn.vecDSL/src/org/ftn/vecDSL/VecDSL.xtext"):
            (cls.base / part).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy(ROOT / part, cls.base / part)
        shutil.copytree(ROOT / "org.ftn.vecDSL.tests" / "src", cls.base / "org.ftn.vecDSL.tests" / "src")
        shutil.copytree(ROOT / "org.ftn.vecDSL.tests" / "samples", cls.base / "org.ftn.vecDSL.tests" / "samples",
                        ignore=shutil.ignore_patterns("generated"))
        for vendor in CONVERTED:
            matrix(cls.base, vendor).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy(matrix(ROOT, vendor), matrix(cls.base, vendor))

    @classmethod
    def tearDownClass(cls):
        cls.scratch.cleanup()

    def setUp(self):
        self.work = Path(self.scratch.name) / self.id().split(".")[-1]
        if self.work.exists():
            shutil.rmtree(self.work, onerror=_writable)
        shutil.copytree(self.base, self.work)

    def edit(self, vendor, change):
        path = matrix(self.work, vendor)
        text = path.read_text(encoding="utf-8")
        new = change(text)
        self.assertNotEqual(new, text, "the edit changed nothing")
        path.write_text(new, encoding="utf-8", newline="\n")

    def rows(self, vendor):
        return [line for line in matrix(self.work, vendor).read_text(encoding="utf-8").split("\n")
                if line.startswith("| ") and not line.startswith("| construct |")]

    def set_cell(self, vendor, key, column, value):
        for line in self.rows(vendor):
            parts = [p.strip() for p in re.split(r"(?<!\\)\|", line.strip()[1:-1])]
            if parts[0] == key:
                parts[column] = value
                self.edit(vendor, lambda t, old=line: t.replace(old, "| " + " | ".join(parts) + " |", 1))
                return
        self.fail(f"no row {key}")

    def failing(self, vendor, needle):
        result = run(vendor, self.work, "--check")
        self.assertEqual(result.returncode, 1, result.stdout)
        self.assertIn(needle, result.stdout)

    def test_copy_passes(self):
        for vendor in CONVERTED:
            with self.subTest(vendor=vendor):
                result = run(vendor, self.work, "--check")
                self.assertEqual(result.returncode, 0, result.stdout[-2000:])

    def test_status_outside_the_four_fails(self):
        for vendor in CONVERTED:
            with self.subTest(vendor=vendor):
                self.set_cell(vendor, "Method Count", 2, "partly")
                self.failing(vendor, "row Method Count: status 'partly'")

    def test_missing_row_fails(self):
        for vendor in CONVERTED:
            with self.subTest(vendor=vendor):
                line = next(line for line in self.rows(vendor) if line.startswith("| Method Count |"))
                self.edit(vendor, lambda t: t.replace(line + "\n", "", 1))
                self.failing(vendor, "row Method Count missing")

    def test_row_outside_the_model_fails(self):
        self.edit("milvus", lambda t: t.replace("| Method Count |", "| Method Tally |", 1))
        self.failing("milvus", "row Method Tally is not a construct of the model")

    def test_unknown_test_name_fails(self):
        for vendor in ("weaviate", "pgvector"):
            with self.subTest(vendor=vendor):
                self.set_cell(vendor, "Method Count", 7, "NoSuchTest#nothing")
                self.failing(vendor, "test NoSuchTest#nothing not found")

    def test_missing_reference_fails_except_lancedb(self):
        self.set_cell("chroma", "Method Count", 6, "")
        self.failing("chroma", "row Method Count: no reference")
        self.set_cell("lancedb", "Method Count", 6, "")
        self.assertEqual(run("lancedb", self.work, "--check").returncode, 0)

    def test_stale_footer_fails_and_the_write_mode_restores_it(self):
        for vendor in CONVERTED:
            with self.subTest(vendor=vendor):
                path = matrix(self.work, vendor)
                good = path.read_bytes()
                self.edit(vendor, lambda t: re.sub(r"(\n(?:\d+ rows\. )?Counts[^\n]*?native )(\d+)",
                                                   lambda m: m.group(1) + str(int(m.group(2)) + 1), t, count=1))
                self.failing(vendor, "stale")
                result = run(vendor, self.work)
                self.assertEqual(result.returncode, 0, result.stdout)
                self.assertEqual(path.read_bytes(), good)
                self.assertIn("unchanged", run(vendor, self.work).stdout)

    def test_rows_out_of_order_are_stale(self):
        rows = self.rows("chroma")
        self.edit("chroma", lambda t: t.replace(rows[0] + "\n" + rows[1], rows[1] + "\n" + rows[0], 1))
        self.failing("chroma", "stale")

    def test_honest_test_column(self):
        """A method feature row in the rule's scope that names a sample test whose statements do not write it fails."""
        sys.path.insert(0, str(TOOLS / "coverage"))
        import test_columns  # noqa: E402
        for vendor, coverage_test in HONEST.items():
            with self.subTest(vendor=vendor):
                full = f"{coverage_test}#generatesTheFullSampleInEveryLanguage"
                demo = next(line for line in (ROOT / "org.ftn.vecDSL.tests/src").rglob("*GeneratorTest.java")
                            if line.stem.lower() == f"{vendor}generatortest")
                demo = f"{demo.stem}#generatesEveryHostLanguage"
                outside = f"{coverage_test}#generatesConstructsOutsideTheRunnableSample"
                found = test_columns.exercising(ROOT, vendor, coverage_test, full, demo, outside)
                target = None
                for line in self.rows(vendor):
                    parts = [p.strip() for p in re.split(r"(?<!\\)\|", line.strip()[1:-1])]
                    if "." in parts[0] and parts[2] in ("native", "concealed") and parts[7] == full \
                            and parts[0] not in found[outside] and "generation pending" not in parts[8] \
                            and not parts[8].startswith("the statement is"):
                        target = parts[0]
                        break
                self.assertIsNotNone(target, "no row to edit")
                self.set_cell(vendor, target, 7, outside)
                self.failing(vendor, f"row {target}: test {outside}")


if __name__ == "__main__":
    unittest.main()
