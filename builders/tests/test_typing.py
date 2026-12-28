"""Static typing: mypy --strict is clean on the package, the generator and the examples, and rejects the wrong
programs of `typing/` with the expected errors on the expected lines; the same programs fail at run time with a
`BuilderError` for callers that do not run a type checker (an LLM's code, a notebook)."""

from __future__ import annotations

import re
import runpy
from pathlib import Path

import pytest

from conftest import EXAMPLES, ROOT, TYPING, mypy
from vecdsl_builder import BuilderError


def expected_samples() -> int:
    """The number of samples as ci/expected.env counts them (SAMPLES); a session that adds a sample moves it
."""
    for line in (ROOT / "ci" / "expected.env").read_text(encoding="utf-8").splitlines():
        if line.startswith("SAMPLES="):
            return int(line[len("SAMPLES="):].strip())
    raise AssertionError("SAMPLES is missing from ci/expected.env")


CASES = sorted(TYPING.glob("*.py"))
# A path can hold a drive letter on Windows (C:\\...), so the file part ends at ".py:".
_ERROR = re.compile(r"^(?P<file>.+?\.py):(?P<line>\d+):(?P<col>\d+): error: (?P<message>.*)$")


def _expected(path: Path) -> dict[int, list[str]]:
    out: dict[int, list[str]] = {}
    for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
        if "  # E: " in line:
            out[number] = [line.split("  # E: ", 1)[1].strip()]
    return out


def test_package_is_mypy_strict_clean() -> None:
    done = mypy(ROOT / "builders/python/src/vecdsl_builder")
    assert done.returncode == 0, done.stdout


def test_generator_is_mypy_strict_clean() -> None:
    done = mypy(ROOT / "builders/generator/run.py", ROOT / "builders/generator/vecdsl_buildergen")
    assert done.returncode == 0, done.stdout


def test_examples_are_mypy_strict_clean() -> None:
    files = sorted(EXAMPLES.glob("*.py")) + [ROOT / "builders/python/examples/quickstart.py"]
    assert len(files) == expected_samples() + 1  # every sample and quickstart.py
    done = mypy(*files)
    assert done.returncode == 0, done.stdout


@pytest.mark.parametrize("case", CASES, ids=[c.stem for c in CASES])
def test_wrong_program_is_rejected_with_the_expected_errors(case: Path) -> None:
    expected = _expected(case)
    assert expected, f"{case.name} marks no expected error"
    done = mypy(case)
    assert done.returncode == 1, done.stdout
    found: dict[int, list[str]] = {}
    for line in done.stdout.splitlines():
        match = _ERROR.match(line)
        if match:
            found.setdefault(int(match["line"]), []).append(match["message"])
    assert sorted(found) == sorted(expected), done.stdout
    for number, (needle,) in expected.items():
        assert any(needle in message for message in found[number]), f"line {number}: {found[number]}"


@pytest.mark.parametrize("case", CASES, ids=[c.stem for c in CASES])
def test_wrong_program_fails_at_run_time(case: Path) -> None:
    with pytest.raises((BuilderError, TypeError)):
        runpy.run_path(str(case))
