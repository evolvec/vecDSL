#!/usr/bin/env python3
"""Tests of the repository fixes, each failing before its fix and passing after it, on
Linux as on Windows: Windows' text mode is emulated where the bug needs it (the pure-Python io module with
os.linesep = "\\r\\n", which is what the C io module does on Windows).

  python ci/test_platform_fixes.py          (or: python -m unittest ci/test_platform_fixes.py)
"""
from __future__ import annotations

import _pyio
import builtins
import contextlib
import io
import json
import os
import sys
import tempfile
import types
import unittest
from collections.abc import Iterator
from pathlib import Path

if sys.version_info < (3, 11):
    sys.exit("ci/test_platform_fixes.py needs Python 3.11 or later, as vdbc-tck/run_tck.py")
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "vdbc-tck"))
sys.path.insert(0, str(ROOT / "vdbc-tck" / "tools"))


@contextlib.contextmanager
def windows_text_mode() -> Iterator[None]:
    """open(), io.open() and Path.open() translate "\\n" to "\\r\\n" in text mode, as on Windows."""
    saved = (builtins.open, io.open, os.linesep)

    def opener(*args, **kwargs):  # type: ignore[no-untyped-def]
        return _pyio.open(*args, **kwargs)

    builtins.open = opener  # type: ignore[assignment]
    io.open = opener  # type: ignore[assignment]
    os.linesep = "\r\n"
    try:
        yield
    finally:
        builtins.open, io.open, os.linesep = saved  # type: ignore[misc]


class Emulation(unittest.TestCase):
    def test_the_emulation_reproduces_windows(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp, "a.txt")
            with windows_text_mode():
                path.write_text("a\n", encoding="utf-8")  # platform-ok: PL5 the emulated bug, on purpose
            self.assertEqual(path.read_bytes(), b"a\r\n")
            with windows_text_mode():
                path.write_text("a\n", encoding="utf-8", newline="\n")
            self.assertEqual(path.read_bytes(), b"a\n")


class Gate3Table(unittest.TestCase):
    """vdbc-tck/tools/gate3_table.py wrote the committed gate3_runs.json with CRLF on Windows."""

    def test_fill_writes_lf(self) -> None:
        import gate3_table
        with tempfile.TemporaryDirectory(prefix="gate3 ") as tmp:
            data = Path(tmp, "gate3_runs.json")
            rows = json.loads((ROOT / "vdbc-tck" / "tools" / "gate3_runs.json").read_text(encoding="utf-8"))
            data.write_text(json.dumps(rows, indent=2) + "\n", encoding="utf-8", newline="\n")
            run = Path(tmp, "run 1")
            run.mkdir()
            (run / "report-python-execute.json").write_text(json.dumps(
                {"totals": {"cases": 3, "pass": 3, "fail": 0, "skip": 0}, "checks": [{}, {}]}), encoding="utf-8",
                newline="\n")
            saved, gate3_table.DATA = gate3_table.DATA, data
            out = Path(tmp, "table.md")
            try:
                with windows_text_mode(), contextlib.redirect_stdout(io.StringIO()):
                    gate3_table.main(["--fill", rows["rows"][0]["vendor"], str(run), "--out", str(out)])
            finally:
                gate3_table.DATA = saved
            self.assertNotIn(b"\r", data.read_bytes())
            self.assertNotIn(b"\r", out.read_bytes())

    def test_the_committed_file_is_lf(self) -> None:
        self.assertNotIn(b"\r", (ROOT / "vdbc-tck" / "tools" / "gate3_runs.json").read_bytes())


class PythonAdapterFixture(unittest.TestCase):
    """The Python adapter's fixture files carry the case's text byte for byte, as the TypeScript and Java adapters'."""

    def test_fixture_bytes(self) -> None:
        import python_adapter
        cwd = os.getcwd()
        with tempfile.TemporaryDirectory(prefix="fixture ") as tmp:
            fresh = types.SimpleNamespace(folder=tmp)
            try:
                with windows_text_mode():
                    python_adapter.Fresh.chdir(fresh, {"big.jsonl": '{"id": 1}\n{"id": 2}\n'})  # type: ignore[arg-type]
            finally:
                os.chdir(cwd)
            self.assertEqual(Path(tmp, "fixture", "big.jsonl").read_bytes(), b'{"id": 1}\n{"id": 2}\n')


class RunTckAdapterCommand(unittest.TestCase):
    """run_tck.py split the adapter command with shlex(posix=False) on Windows, which keeps the quotes of a quoted
    program or class path (a checkout folder with a space)."""

    def test_split_command(self) -> None:
        import run_tck
        for windows in (False, True):
            with self.subTest(windows=windows):
                self.assertEqual(run_tck.split_command('"C:/a b/python.exe" vdbc-tck/tools/python_adapter.py',
                                                       windows=windows),
                                 ["C:/a b/python.exe", "vdbc-tck/tools/python_adapter.py"])
                self.assertEqual(run_tck.split_command('java -cp "C:/a b/x.jar;C:/c/y.jar" org.A', windows=windows),
                                 ["java", "-cp", "C:/a b/x.jar;C:/c/y.jar", "org.A"])
                self.assertEqual(run_tck.split_command("node vdbc-typescript/tck/adapter.mjs", windows=windows),
                                 ["node", "vdbc-typescript/tck/adapter.mjs"])
        self.assertEqual(run_tck.split_command(r"C:\Users\x\python.exe a.py", windows=True),
                         [r"C:\Users\x\python.exe", "a.py"])


class JavaCoreSpaces(unittest.TestCase):
    """vdbc-java/core/check.sh listed the API sources by absolute path in a javac argfile, which splits a path with a
    space; ci/java-core.sh and the Java server jobs handed the adapter's class path unquoted to run_tck.py."""

    def test_api_sources_are_relative(self) -> None:
        text = (ROOT / "vdbc-java" / "core" / "check.sh").read_text(encoding="utf-8")
        self.assertNotIn('find "$api" -name', text)
        self.assertIn("find ../../vdbc/api/java -name", text)

    def test_adapter_class_path_quoted(self) -> None:
        for name in ("java-core.sh", "java-drivers-servers.sh", "java-drivers-chroma-weaviate.sh"):
            with self.subTest(script=name):
                text = (ROOT / "ci" / name).read_text(encoding="utf-8")
                self.assertNotIn('--adapter "java -cp $classpath ', text)
                self.assertIn('--adapter "java -cp \\"$classpath\\" ', text)


class ToolchainWheelText(unittest.TestCase):
    """build_wheel.py writes THIRD-PARTY.md and pyproject.toml of the wheel; release.yml builds it on Windows too."""

    def test_writes_state_newline(self) -> None:
        text = (ROOT / "vdbc-python" / "toolchain" / "tools" / "build_wheel.py").read_text(encoding="utf-8")
        self.assertIn('"The notices the jar carries are in `legal/vecdsl-cli/`.\\n", encoding="utf-8", newline="\\n")',
                      text)
        self.assertIn('pyproject.write_text(text, encoding="utf-8", newline="\\n")', text)


if __name__ == "__main__":
    unittest.main()
