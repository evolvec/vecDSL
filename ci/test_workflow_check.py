#!/usr/bin/env python3
"""Tests of ci/workflow_check.py on stand-in workflows and on the repository's own.
Usage: python ci/test_workflow_check.py
"""
from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import workflow_check  # noqa: E402

README = ("# ci\n\n## Test-only credentials\n\n| variable | value | where |\n|---|---|---|\n"
          "| POSTGRES_PASSWORD | `ci-password` | a service |\n\n## Other\n\n| a | `not-listed` |\n")
FORK_CHECKOUT = """on:
  pull_request_target:
jobs:
  label:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v6
        with:
          ref: ${{ github.event.pull_request.head.sha }}
      - run: make
"""
PR_SECRET = """on: [push, pull_request]
jobs:
  tck:
    runs-on: ubuntu-latest
    environment: pinecone
    if: github.ref == 'refs/heads/main'
    env:
      VECDSL_PINECONE_API_KEY: ${{ secrets.PINECONE_API_KEY }}
    steps:
      - run: bash ci/tck.sh
"""
PROTECTED = """on:
  workflow_dispatch:
  schedule:
    - cron: "17 3 * * 1"
permissions:
  contents: read
jobs:
  pinecone:
    runs-on: ubuntu-latest
    environment: pinecone
    if: github.ref == 'refs/heads/main'
    steps:
      - uses: actions/checkout@v6
      - run: bash ci/pinecone.sh
        env:
          VECDSL_PINECONE_API_KEY: ${{ secrets.PINECONE_API_KEY }}
          GITHUB_TOKEN: ${{ secrets.GITHUB_TOKEN }}
"""
SERVICE = """on:
  pull_request:
jobs:
  servers:
    runs-on: ubuntu-latest
    services:
      pgvector:
        image: pgvector/pgvector:0.8.7-pg18-trixie
        env:
          POSTGRES_PASSWORD: ci-password
    env:
      VECDSL_REDIS_PASSWORD: not-listed
    steps:
      - uses: actions/checkout@v6
"""


class Rules(unittest.TestCase):
    def setUp(self) -> None:
        self.dir = tempfile.TemporaryDirectory()
        self.root = Path(self.dir.name)
        (self.root / "ci").mkdir()
        (self.root / "ci" / "README.md").write_bytes((README).encode("utf-8"))

    def tearDown(self) -> None:
        self.dir.cleanup()

    def problems(self, text: str) -> list[str]:
        path = self.root / ".github" / "workflows" / "w.yml"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes((text).encode("utf-8"))
        return workflow_check.check(path, self.root)

    def test_w1_pull_request_target_checking_out_the_fork(self) -> None:
        found = self.problems(FORK_CHECKOUT)
        self.assertEqual(len(found), 1)
        self.assertIn("W1 job label", found[0])
        self.assertEqual(self.problems(FORK_CHECKOUT.replace("          ref: ${{ github.event.pull_request.head.sha }}\n", "")), [])

    def test_w1_a_git_fetch_of_the_pull_request(self) -> None:
        text = FORK_CHECKOUT.replace("      - run: make\n", "      - run: git fetch origin pull/${{ github.event.number }}/head && git checkout FETCH_HEAD\n")
        text = text.replace("          ref: ${{ github.event.pull_request.head.sha }}\n", "")
        self.assertTrue(any("W1" in p for p in self.problems(text)))

    def test_w2_a_secret_in_a_workflow_a_pull_request_runs(self) -> None:
        found = self.problems(PR_SECRET)
        self.assertEqual(len(found), 1)
        self.assertIn("W2 job tck: secret PINECONE_API_KEY: triggers push, pull_request", found[0])

    def test_w2_the_protected_manual_and_scheduled_workflow_passes(self) -> None:
        self.assertEqual(self.problems(PROTECTED), [])

    def test_w2_no_environment_and_not_main(self) -> None:
        text = PROTECTED.replace("    environment: pinecone\n", "").replace("    if: github.ref == 'refs/heads/main'\n", "")
        found = self.problems(text)
        self.assertEqual(len(found), 1)
        self.assertIn("no protected environment", found[0])
        self.assertIn("not restricted to main", found[0])

    def test_w2_a_workflow_level_secret(self) -> None:
        text = PROTECTED.replace("permissions:\n", "env:\n  KEY: ${{ secrets.PINECONE_API_KEY }}\npermissions:\n")
        self.assertTrue(any("outside a job" in p for p in self.problems(text)))

    def test_w3_any_secret_in_pull_request_target(self) -> None:
        text = PROTECTED.replace("  workflow_dispatch:\n", "  pull_request_target:\n")
        self.assertTrue(any("W3" in p for p in self.problems(text)))

    def test_w4_plain_credentials_must_be_documented_test_values(self) -> None:
        found = self.problems(SERVICE)
        self.assertEqual(len(found), 1)
        self.assertIn("W4 VECDSL_REDIS_PASSWORD", found[0])


class Repository(unittest.TestCase):
    def test_the_repository_workflows_pass(self) -> None:
        root = HERE.parent
        files = sorted((root / ".github" / "workflows").glob("*.yml"))
        if not files:
            self.skipTest("not inside the repository")
        self.assertEqual([p for f in files for p in workflow_check.check(f, root)], [])


if __name__ == "__main__":
    unittest.main(verbosity=1)
