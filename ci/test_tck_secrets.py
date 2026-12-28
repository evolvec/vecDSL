#!/usr/bin/env python3
"""Tests of ci/tck_secrets.py. Usage: python ci/test_tck_secrets.py"""
from __future__ import annotations

import contextlib
import io
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import tck_secrets  # noqa: E402


class Check(unittest.TestCase):
    def setUp(self) -> None:
        self.dir = tempfile.TemporaryDirectory()
        self.root = Path(self.dir.name)
        self.expected = self.root / "vdbc-tck" / "expected"
        (self.expected / "milvus_coverage3" / "milvus").mkdir(parents=True)
        (self.expected / "milvus_coverage3" / "milvus" / "results.json").write_bytes(
            json.dumps({"statements": [{"label": "shelfCount", "kind": "VALUE", "value": 6}]}).encode("utf-8"))

    def tearDown(self) -> None:
        self.dir.cleanup()

    def run_check(self, env: dict[str, str]) -> tuple[int, str]:
        out = io.StringIO()
        with mock.patch.dict(os.environ, env, clear=True), contextlib.redirect_stdout(out):
            status = tck_secrets.main(["--root", str(self.root)])
        return status, out.getvalue()

    def test_a_clean_tree_passes(self) -> None:
        status, out = self.run_check({"VECDSL_PGVECTOR_PASSWORD": "pg-S3cret-value"})
        self.assertEqual(status, 0)
        self.assertIn("0 files hold a value", out)

    def test_a_recording_with_the_value_of_a_secret_variable(self) -> None:
        path = self.expected / "milvus_coverage3" / "milvus" / "explain.json"
        path.write_bytes((json.dumps({"spec": {"secret": "pg-S3cret-value"}})).encode("utf-8"))
        status, out = self.run_check({"VECDSL_PGVECTOR_PASSWORD": "pg-S3cret-value", "HOME": "/home/x"})
        self.assertEqual(status, 1)
        self.assertIn("FAIL vdbc-tck/expected/milvus_coverage3/milvus/explain.json: 1 occurrences", out)
        self.assertNotIn("pg-S3cret-value", out)  # the value is never printed
        self.assertNotIn("VECDSL_PGVECTOR_PASSWORD", out)  # nor the variable's name

    def test_the_fixed_test_secret_of_dec2_16_without_any_variable(self) -> None:
        (self.expected / "x.json").write_bytes(('{"access_key_value": "minioadmin"}').encode("utf-8"))
        status, out = self.run_check({})
        self.assertEqual(status, 1)
        self.assertIn("x.json: 1 occurrences", out)

    def test_a_value_as_json_escapes_it(self) -> None:
        (self.expected / "y.json").write_bytes((json.dumps({"t": 'pa"ss\\word'})).encode("utf-8"))
        status, _out = self.run_check({"VECDSL_REDIS_PASSWORD": 'pa"ss\\word'})
        self.assertEqual(status, 1)

    def test_short_values_and_other_variables_are_not_searched(self) -> None:
        (self.expected / "z.json").write_bytes(('{"v": 6, "path": "/home/x"}').encode("utf-8"))
        status, out = self.run_check({"VECDSL_MILVUS_TOKEN": "6", "HOME": "/home/x"})
        self.assertEqual(status, 0)
        self.assertIn("1 too short to search", out)


class Repository(unittest.TestCase):
    def test_the_repository_recordings_hold_no_fixed_test_secret(self) -> None:
        folder = HERE.parent / "vdbc-tck" / "expected"
        if not folder.is_dir():
            self.skipTest("not inside the repository")
        self.assertEqual(tck_secrets.scan(folder, list(tck_secrets.FIXED_TEST_SECRETS)), [])


if __name__ == "__main__":
    unittest.main(verbosity=1)
