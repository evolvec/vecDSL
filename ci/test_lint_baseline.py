#!/usr/bin/env python3
"""Tests of ci/lint_baseline.py. Run: python ci/test_lint_baseline.py"""
from __future__ import annotations

import contextlib
import io
import subprocess
import sys
import tempfile
import unittest
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import lint_baseline as lb  # noqa: E402


def finding(text: str, rule: str = "F401", path: str = "a.py", line: int = 1) -> lb.Finding:
    return lb.Finding(rule, path, line, text, "message")


class Compare(unittest.TestCase):
    def test_a_known_finding_passes_on_another_line(self) -> None:
        self.assertEqual(lb.compare([finding("import os", line=9)], Counter([finding("import os").key])),
                         ([], Counter()))

    def test_a_second_finding_on_the_same_text_is_new(self) -> None:
        new, fixed = lb.compare([finding("import os"), finding("import os", line=2)],
                                Counter([finding("import os").key]))
        self.assertEqual([f.line for f in new], [2])
        self.assertFalse(fixed)

    def test_a_fixed_finding_is_named(self) -> None:
        self.assertEqual(lb.compare([], Counter([finding("import os").key]))[1].total(), 1)


class Command(unittest.TestCase):
    """The command on a repository of its own, with a stand-in for the linter."""

    def setUp(self) -> None:
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name).resolve()
        (self.root / "ci").mkdir()
        self.baseline = self.root / "ci" / "ruff_baseline.jsonl"
        self.found: list[lb.Finding] = []
        original = lb.LINTERS["ruff"]
        lb.LINTERS["ruff"] = lambda root: self.found
        self.addCleanup(lambda: lb.LINTERS.__setitem__("ruff", original))

    def run_command(self, *options: str) -> tuple[int, str]:
        out = io.StringIO()
        out.reconfigure = lambda **_: None  # type: ignore[attr-defined]
        with contextlib.redirect_stdout(out):
            status = lb.main(["ruff", "--root", str(self.root), *options])
        return status, out.getvalue()

    def test_rewrite_then_check(self) -> None:
        self.found = [finding("é = 1"), finding("é = 1", line=5), finding("import os")]
        self.assertEqual(self.run_command("--rewrite")[0], 0)
        self.assertEqual(self.baseline.read_bytes().count(b"\n"), 2)
        self.assertIn('"count": 2', self.baseline.read_text(encoding="utf-8"))
        self.assertEqual(self.run_command()[0], 0)

    def test_a_new_finding_fails_and_prune_does_not_accept_it(self) -> None:
        self.found = [finding("import os")]
        self.run_command("--rewrite")
        self.found.append(finding("import re", line=2))
        for options in ((), ("--prune",)):
            status, text = self.run_command(*options)
            self.assertEqual(status, 1)
            self.assertIn("FAIL a.py:2: F401", text)

    def test_a_fixed_finding_fails_until_it_is_pruned(self) -> None:
        self.found = [finding("import os"), finding("import re", line=2)]
        self.run_command("--rewrite")
        del self.found[0]
        self.assertEqual(self.run_command()[0], 1)
        self.assertEqual(self.run_command("--prune")[0], 0)
        self.assertEqual(self.run_command()[0], 0)
        self.assertNotIn("import os", self.baseline.read_text(encoding="utf-8"))


class Linters(unittest.TestCase):
    """The installed linters report a finding in a file of a scratch repository."""

    def scratch(self, name: str, text: str) -> Path:
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        root = Path(folder.name).resolve()
        (root / name).write_text(text, encoding="utf-8", newline="\n")
        (root / "ruff.toml").write_text('[lint]\nselect = ["F"]\n', encoding="utf-8", newline="\n")
        subprocess.run(["git", "init", "-q", str(root)], check=True)
        subprocess.run(["git", "-C", str(root), "add", name], check=True)
        return root

    def test_ruff(self) -> None:
        found = lb.ruff(self.scratch("a.py", "import os\n"))
        self.assertEqual([(f.rule, f.path, f.text) for f in found], [("F401", "a.py", "import os")])

    def test_shellcheck(self) -> None:
        found = lb.shellcheck(self.scratch("a.sh", "#!/usr/bin/env bash\ncd \"$1\"\n"))
        self.assertEqual([(f.rule, f.path, f.line) for f in found], [("SC2164", "a.sh", 2)])


if __name__ == "__main__":
    unittest.main()
