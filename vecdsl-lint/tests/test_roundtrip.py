"""Acceptance item 2: every corpus program in each detection form of each host, extracted byte for byte, with the
diagnostics of the .vecDSL file at the host positions the generator recorded."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path
from typing import Any

import pytest
from roundtrip import Wrapped, all_forms, corpus, read_program, wrap

from vecdsl_lint.check import check_fragment
from vecdsl_lint.extract import extract

PROGRAMS = corpus()
FORMS = all_forms()
CASES = [(program, form) for program in PROGRAMS for form in FORMS]


def _position(text: str, offset: int) -> tuple[int, int]:
    """Independent of vecdsl_lint.positions: 1-based line (LF, CR LF, CR) and UTF-16 column of a code point offset."""
    line, start, i = 1, 0, 0
    while i < offset:
        if text[i] == "\r" and i + 1 < len(text) and text[i + 1] == "\n":
            i += 1
        if text[i] in "\r\n":
            line += 1
            start = i + 1
        i += 1
    return line, len(text[start:offset].encode("utf-16-le")) // 2 + 1


def _index(program: str, line: int, column: int) -> int:
    """Code point index of a 1-based line (LF) and UTF-16 column in the program text."""
    lines = program.split("\n")
    base = sum(len(text) + 1 for text in lines[:line - 1])
    current = lines[line - 1] if line - 1 < len(lines) else ""
    units = 0
    index = 0
    while units < column - 1 and index < len(current):
        units += 2 if ord(current[index]) > 0xFFFF else 1
        index += 1
    return min(base + index, len(program))


def test_counts() -> None:
    assert len(PROGRAMS) == 29 + 8 + 1  # redis_coverage
    assert len(FORMS) == 12
    assert len(CASES) == 456  # redis_coverage


@pytest.mark.parametrize("program,form", CASES, ids=lambda x: getattr(x, "stem", None) or getattr(x, "name", "?"))
def test_extracted_byte_for_byte(program: Path, form: Any) -> None:
    text = read_program(program)
    wrapped = wrap(text, form)
    result = extract(wrapped.text, f"x{wrapped.suffix}")
    assert len(result.fragments) == 1, [f.code for f in result.findings]
    fragment = result.fragments[0]
    assert fragment.form.value == wrapped.form
    assert fragment.text.encode("utf-8") == text.encode("utf-8")
    assert [unit.start for unit in fragment.units] == wrapped.positions
    assert fragment.closing == wrapped.closing
    assert not [f for f in result.findings if f.code != "VL001"]


class _Cached:
    """The real toolchain, asked once per distinct text (the texts are byte-for-byte equal, as tested above)."""

    def __init__(self, toolchain: Any) -> None:
        self.toolchain = toolchain
        self.cache: dict[str, dict[str, Any]] = {}

    def targets(self) -> list[str]:
        return list(self.toolchain.targets())

    def prepare(self, text: str, target: str, host: str | None) -> dict[str, Any]:
        key = f"{target}\0{host}\0{text}"
        if key not in self.cache:
            self.cache[key] = self.toolchain.prepare(text, target, host)
        return self.cache[key]


@pytest.fixture(scope="module")
def baseline(jar: Path, tmp_path_factory: pytest.TempPathFactory) -> dict[str, list[dict[str, Any]]]:
    """`vecdsl check --json` of every corpus file, one JVM (the error projection of VDBC SPEC 8.1)."""
    out = tmp_path_factory.mktemp("check")
    subprocess.run(["java", "-jar", str(jar), "check", "--json", "-o", str(out), *map(str, PROGRAMS)],
                   capture_output=True, check=False)
    documents = {}
    for program in PROGRAMS:
        document = json.loads((out / f"{program.stem}.json").read_text(encoding="utf-8"))
        documents[program.stem] = document["diagnostics"]
    return documents


def test_baseline_has_errors(baseline: dict[str, list[dict[str, Any]]]) -> None:
    assert sum(1 for errors in baseline.values() if errors) >= 8  # the negative corpus and the stress program


def test_diagnostics_at_the_recorded_positions(toolchain: Any, baseline: dict[str, list[dict[str, Any]]]) -> None:
    cached = _Cached(toolchain)
    default = cached.targets()[0]
    checked = 0
    for program, form in CASES:
        text = read_program(program)
        wrapped: Wrapped = wrap(text, form)
        result = extract(wrapped.text, f"x{wrapped.suffix}")
        fragment = result.fragments[0]
        findings = check_fragment(fragment, 0, wrapped.host, cached, None, default)
        errors = sorted((f.line, f.column, f.code, f.message) for f in findings if f.severity == "error")
        expected = []
        for error in baseline[program.stem]:
            index = _index(text, int(error["line"]), int(error["column"]))
            offset = wrapped.positions[index] if index < len(text) else wrapped.closing
            line, column = _position(wrapped.text, offset)
            expected.append((line, column, error["code"], error["message"]))
        assert errors == sorted(expected), f"{program.name} in {form.name}"
        checked += 1
    assert checked == 456  # redis_coverage
