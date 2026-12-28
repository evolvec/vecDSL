"""The generator: up to date, deterministic, every $def covered, grammar-derived required fields hold in the IR."""

from __future__ import annotations

import json
import subprocess
import sys

from conftest import ROOT, SAMPLE_NAMES, Parsed

sys.path.insert(0, str(ROOT / "builders" / "generator"))

import run as generator  # noqa: E402
from vecdsl_buildergen import model  # noqa: E402


def _model() -> model.Model:
    return model.load(ROOT / generator.SCHEMA, ROOT / generator.GRAMMAR)


def test_check_mode_reports_up_to_date() -> None:
    done = subprocess.run([sys.executable, str(ROOT / "builders/generator/run.py"), "all", "--check"],
                          capture_output=True, text=True)
    assert done.returncode == 0, done.stdout + done.stderr
    assert "$defs covered: 260 of 260; gaps: 0" in done.stdout
    assert "generated files up to date" in done.stdout


def test_two_runs_are_byte_equal_and_equal_the_files_on_disk() -> None:
    first = generator.outputs("all", _model())
    second = generator.outputs("all", _model())
    assert first == second
    for path, data in first.items():
        assert path.read_bytes() == data, path


def test_every_def_is_covered_and_no_gap() -> None:
    m = _model()
    schema = json.loads((ROOT / generator.SCHEMA).read_text(encoding="utf-8"))
    assert m.defs_total == len(schema["$defs"]) == 260
    assert m.covered == 260
    assert m.gaps == []
    report = generator.report(m)
    assert report["enumerations"] == 59 and report["unions"] == 66
    assert report["nodeClasses"] == 131 and report["documentTypes"] == ["span", "document", "diagnostic",
                                                                        "diagnostics"]


def test_required_fields_are_never_null_in_the_samples(parsed: dict[str, Parsed]) -> None:
    """A field is required in the builder when every grammar derivation of its class assigns it. The IR of
    every sample must then hold a value for it; a null would mean the derivation is wrong."""
    m = _model()
    required = {n.tag: [p.json for p in n.props if p.required] for n in m.nodes if n.tag}
    missing: list[str] = []

    def walk(value: object, where: str) -> None:
        if isinstance(value, dict):
            for key in required.get(str(value.get("$type")), []):
                if value.get(key) is None:
                    missing.append(f"{where}: {value.get('$type')}.{key}")
            for key, item in value.items():
                walk(item, f"{where}/{key}")
        elif isinstance(value, list):
            for index, item in enumerate(value):
                walk(item, f"{where}/{index}")

    for name in SAMPLE_NAMES:
        walk(parsed[name].ir["program"], name)
    assert missing == []
    assert sum(len(v) for v in required.values()) >= 150
