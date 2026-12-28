#!/usr/bin/env python3
"""Tests of ci/count_audit.py. Standard library only.

Stand-in trees under the system's temporary folder: a sample added without its deltas must fail the audit, the deltas
must make it pass, and the audit must never write ci/expected.env. The stand-in TCK runner builds 74 Core cases per
conformance program and, at level Execute, 9 cases per program plus 2 for every recorded results.json of the target,
which is the shape of vdbc-tck/run_tck.py's case lists. The last test runs the audit on the repository itself.
Usage: python ci/test_count_audit.py
"""
from __future__ import annotations

import contextlib
import hashlib
import io
import sys
import tempfile
import unittest
import xml.etree.ElementTree as ElementTree
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import count_audit  # noqa: E402

RUNNER = '''
from pathlib import Path
ROOT = Path(__file__).resolve().parent.parent
class Check:
    def __init__(self, id, level):
        self.id, self.level = id, level
    def runs_at(self, level):
        return self.level == "core" or level == "execute"
def load_checks():
    return [Check("T-CORE", "core"), Check("T-EXEC", "execute")]
def build(check, targets):
    programs = sorted(p for p in (ROOT / "spec" / "conformance").iterdir() if (p / "program.vecDSL").is_file())
    if check == "T-CORE":
        return list(range(74 * len(programs)))
    recorded = [p for p in programs for t in targets or [] if (ROOT / "vdbc-tck" / "expected" / p.name / t / "results.json").is_file()]
    return list(range(9 * len(programs) + 2 * len(recorded)))
'''


def write(path: Path, text: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(text.encode("utf-8"))
    return path


class Tree:
    """A stand-in repository with N conformance samples on two targets."""

    def __init__(self, root: Path, samples: int, recorded: int) -> None:
        self.root = root
        write(root / "vdbc-tck" / "run_tck.py", RUNNER)
        for vendor in ("duckdb", "qdrant"):
            write(root / "vdbc-python" / "core" / "src" / "vecdsl" / "_index" / f"{vendor}.json", "{}")
        write(root / "org.ftn.vecDSL.tests" / "samples" / "duckdb_demo.vecDSL", "x")
        for i in range(samples):
            self.add_sample(f"s{i}", recorded=i < recorded)

    def add_sample(self, name: str, recorded: bool) -> None:
        folder = self.root / "spec" / "conformance" / name
        write(folder / "program.vecDSL", "targets [duckdb]\nconnect x\n")
        write(folder / "ir.json", "{}")
        if recorded:
            write(self.root / "vdbc-tck" / "expected" / name / "duckdb" / "results.json", "{}")

    def env(self, samples: int, recorded: int) -> Path:
        core = 74 * samples
        duck = 9 * samples + 2 * recorded
        return write(self.root / "ci" / "expected.env", (
            'VENDORS="duckdb qdrant"\nSAMPLES=1\nCHECK_SUMMARY="1 programs, 0 errors, 0 warnings"\n'
            'GEN_FILES_PER_SAMPLE="duckdb=11 qdrant=14"\nGEN_OWN_FILES=11\n'
            'IR_CHECK_SUMMARY="1 programs, 1 round trips passed, 0 failed"\n'
            f'JAVA_EQUALITY="{2 * 2 * samples} cases, 0 unexpected differences, 8 expected (E1 8, E2 0)"\n'
            f'PY_TCK_CORE="1 checks, {core} cases: {core} passed, 0 failed, 0 skipped"\n'
            f'TS_DRIVER_DUCKDB_TCK="2 checks, {duck + core} cases: {duck + core} passed, 0 failed, 0 skipped"\n'))


def failing(rows: list[tuple[str, str, str, str]]) -> list[str]:
    return [name for status, name, _have, _want in rows if status == "FAIL"]


class Audit(unittest.TestCase):
    def setUp(self) -> None:
        self.dir = tempfile.TemporaryDirectory()
        self.root = Path(self.dir.name)

    def tearDown(self) -> None:
        self.dir.cleanup()

    def test_consistent_tree_passes(self) -> None:
        tree = Tree(self.root, 3, 3)
        self.assertEqual(failing(count_audit.audit(self.root, tree.env(3, 3))), [])

    def test_a_sample_without_its_deltas_fails_every_count_it_moves(self) -> None:
        tree = Tree(self.root, 3, 3)
        env = tree.env(3, 3)
        tree.add_sample("new", recorded=True)
        self.assertEqual(failing(count_audit.audit(self.root, env)),
                         ["JAVA_EQUALITY cases", "PY_TCK_CORE", "TS_DRIVER_DUCKDB_TCK"])

    def test_the_deltas_of_dec3_15_make_it_pass(self) -> None:
        # +28 per sample with 14 targets is +4 here with 2 targets; +74 Core per host; +9 per vendor and +11 on the
        # sample's own target once its results.json is recorded
        tree = Tree(self.root, 3, 3)
        tree.add_sample("new", recorded=True)
        self.assertEqual(failing(count_audit.audit(self.root, tree.env(4, 4))), [])

    def test_the_two_cases_of_a_recording_come_with_the_recording(self) -> None:
        # a sample without a recording: the delta +11 is in expected.env, its results.json is not recorded
        tree = Tree(self.root, 3, 3)
        tree.add_sample("new", recorded=False)
        rows = count_audit.audit(self.root, tree.env(4, 4))
        self.assertEqual(failing(rows), ["TS_DRIVER_DUCKDB_TCK"])
        self.assertIn(("FAIL", "TS_DRIVER_DUCKDB_TCK", "2 checks, 340 cases", "2 checks, 338 cases"), rows)

    def test_the_audit_never_writes(self) -> None:
        tree = Tree(self.root, 2, 2)
        env = tree.env(1, 1)
        before = hashlib.md5(env.read_bytes()).hexdigest()
        self.assertNotEqual(failing(count_audit.audit(self.root, env)), [])
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(count_audit.main(["--root", str(self.root)]), 1)
        self.assertEqual(hashlib.md5(env.read_bytes()).hexdigest(), before)

    def test_refusal_records_two_per_targeted_sample(self) -> None:
        # RefusalRecordsTest runs a sample as written and again without its targets line
        Tree(self.root, 2, 0)
        write(self.root / "spec" / "conformance" / "untargeted" / "program.vecDSL", "connect x\n")
        write(self.root / "spec" / "conformance" / "untargeted" / "ir.json", "{}")
        write(self.root / "spec" / "conformance" / "no_ir" / "program.vecDSL", "targets [duckdb]\n")
        self.assertEqual(count_audit.refusal_records(self.root), 2 + 2 + 2 + 1)
        reports = self.root / "surefire"
        suite = ElementTree.Element("testsuite", name="org.ftn.vecDSL.tests.RefusalRecordsTest", tests="6")
        reports.mkdir()
        ElementTree.ElementTree(suite).write(reports / "TEST-org.ftn.vecDSL.tests.RefusalRecordsTest.xml")
        rows = count_audit.audit(self.root, Tree(self.root, 2, 0).env(2, 0), reports)
        self.assertIn(("FAIL", "RefusalRecordsTest runs (surefire)", "6", "7"), rows)

    def test_pinecone_lines_are_reported_not_compared(self) -> None:
        tree = Tree(self.root, 1, 1)
        env = tree.env(1, 1)
        write(env, env.read_text(encoding="utf-8").replace('VENDORS="duckdb qdrant"', 'VENDORS="duckdb qdrant pinecone"')
              + 'TS_DRIVER_PINECONE_TCK="1 checks, 6 cases: 6 passed, 0 failed, 0 skipped"\n')
        write(self.root / "vdbc-python" / "core" / "src" / "vecdsl" / "_index" / "pinecone.json", "{}")
        rows = [r for r in count_audit.audit(self.root, env) if r[1] == "TS_DRIVER_PINECONE_TCK"]
        self.assertEqual(rows[0][0], "info")


class Repository(unittest.TestCase):
    def test_the_repository_derives_every_count(self) -> None:
        root = HERE.parent
        if not (root / "vdbc-tck" / "run_tck.py").is_file() or not (root / "spec" / "conformance").is_dir():
            self.skipTest("not inside the repository")
        rows = count_audit.audit(root, root / "ci" / "expected.env")
        names = [name for _s, name, _h, _w in rows]
        for key in ("JAVA_EQUALITY cases", "PY_TCK_CORE", "TS_DRIVER_DUCKDB_TCK", "JAVA_DRIVER_VESPA_TCK"):
            self.assertIn(key, names)
        for status, name, _have, want in rows:
            if status != "info":
                self.assertRegex(want, r"^\d+( checks, \d+ cases)?$", name)


if __name__ == "__main__":
    unittest.main(verbosity=1)
