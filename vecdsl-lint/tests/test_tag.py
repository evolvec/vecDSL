"""The vecdsl tag and the Java helper (EMBEDDING.md, sections 9 and 10): the position rules against the parser's golden
file, VL001 only where the tag refuses an interpolation, the helper's call form, and the golden output of
fixtures/tag."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from test_cli import lint

from vecdsl_lint.extract import extract
from vecdsl_lint.tag import SLOT, analyze

ROOT = Path(__file__).resolve().parents[1]
REPO = ROOT.parent
TAG = ROOT / "fixtures" / "tag"


def refusals(template: str) -> list[str | None]:
    """The template with each `${}` as one interpolation."""
    return [v.refusal for v in analyze(template.replace("${}", SLOT))]


def test_the_rules_agree_with_the_parser_on_every_golden_case() -> None:
    golden = json.loads((TAG / "positions.json").read_text(encoding="utf-8"))
    assert golden["format"] == "vecdsl-tag-positions/1"
    texts: dict[str, str] = {}
    wrong = []
    for case in golden["cases"]:
        text = texts.setdefault(case["program"],
                                (REPO / case["program"]).read_text(encoding="utf-8").replace("\r\n", "\n"))
        start, replaced = case["offset"], case["replaced"]
        assert text[start:start + len(replaced)] == replaced, f"{case['program']} changed: run tools/oracle.mjs --write"
        verdict = analyze(text[:start] + SLOT + text[start + len(replaced):])[0]
        if (verdict.refusal is None) != case["value"]:
            wrong.append(f"{case['program']}@{start} {replaced}")
    assert wrong == []
    assert len(golden["cases"]) > 2000
    assert sum(1 for c in golden["cases"] if c["value"]) > 100


@pytest.mark.parametrize("template", [
    "script s\nv: vector-search in d top 3 query vector ${} using e output [id]",
    "script s\nc: count in d where price lte ${} and title eq ${}",
    "script s\nc: count in d where x between ${} to ${}",
    "script s\nc: count in d where c in [${}, \"b\"]",
    "script s\ng: get from d ids [${}, ${}] output [id]",
    "script s\ni: insert into d values [ { id: ${}, title: ${} } ]",
    "script s\nu: update d set { price: ${} } ids [1]",
    "script s\ni: insert into d from-param ${}",
    "script s\nr: recommend in d top 2 positive [${}] negative [${}] using e output [id]",
    "script s\ns: search in d top 3 query text ${} fields [title] output [title]",
])
def test_value_positions(template: str) -> None:
    assert set(refusals(template)) == {None}


@pytest.mark.parametrize(("template", "reason"), [
    ("script s\nc: count in ${}", "position"),
    ("script s\n${}: count in d", "position"),
    ("script s\nv: get from d ids [1] output [${}]", "position"),
    ("script s\nc: count in d where ${} eq 1", "position"),
    ("script s\nv: vector-search in d top ${} query vector [1] using e output [id]", "position"),
    ("script s\nc: count in d where tags length gt ${}", "position"),
    ("script s\nc: count in d where t eq \"a ${}\"", "string"),
    ("script s\n// ${}\nl: list collections", "comment"),
    ("script s\nc: count in d where x eq a${}", "joined"),
    ("script s\nc: count in d where x eq $${}", "joined"),
    ("script s\nversion ${}\nl: list collections", "header"),
    ("script s\nparam p : float = ${}\nl: list collections", "header"),
    ("script ${}\nl: list collections", "header"),
])
def test_refused_positions(template: str, reason: str) -> None:
    assert refusals(template) == [reason]


def _found(path: Path) -> dict[str, object]:
    extraction = extract(path.read_text(encoding="utf-8"), path)
    return {
        "fragments": [[f.form.value, *f.literal_positions()[0], len(f.interpolations)] for f in extraction.fragments],
        "findings": [[f.code, f.severity, f.line, f.column] for f in extraction.findings],
    }


def test_tag_fixture_fragments_and_vl001() -> None:
    found = _found(TAG / "catalog.ts")
    assert found["fragments"] == [["tag", 8, 25, 3], ["tag", 25, 16, 4], ["tag", 34, 16, 1]]
    # value positions give nothing; the refused ones are errors at the `$` of their `${`
    assert found["findings"] == [["VL001", "error", 27, 13], ["VL001", "error", 27, 49], ["VL001", "error", 28, 21],
                                 ["VL001", "error", 28, 39]]


def test_java_helper_fixture_fragments() -> None:
    found = _found(TAG / "Catalog.java")
    # Vecdsl.program(, Vecdsl.of( and the statically imported program(; not List.of(, not a text without `script`
    assert found["fragments"] == [["call", 14, 58, 0], ["call", 26, 50, 0], ["call", 28, 50, 0]]
    assert found["findings"] == []


def test_java_helper_needs_the_import_and_the_receiver(tmp_path: Path) -> None:
    plain = tmp_path / "Plain.java"
    plain.write_text('class Plain { Object p = Vecdsl.program("script s\\nl: list collections"); }\n', encoding="utf-8")
    assert _found(plain)["fragments"] == []
    other = tmp_path / "Other.java"
    other.write_text('import org.ftn.vecdsl.vdbc.embedded.Vecdsl;\n'
                     'class Other { Object p = Helper.program("script s\\nl: list collections");'
                     ' Object q = program("script s\\nl: list collections"); }\n', encoding="utf-8")
    assert _found(other)["fragments"] == []


def test_other_forms_keep_vl001_as_a_warning(tmp_path: Path) -> None:
    source = tmp_path / "f.py"
    source.write_text('import vecdsl\nconnection.prepare(f"script s\\nc: count in d where x eq {x}")\n', encoding="utf-8")
    assert _found(source)["findings"] == [["VL001", "warning", 2, 57]]


def test_tag_fixture_golden_output(jar: Path) -> None:
    run = lint("fixtures/tag", jar=jar)
    assert run.returncode == 1, run.stderr
    assert run.stdout == (TAG / "expected.txt").read_text(encoding="utf-8")


def test_tag_fixture_golden_json(jar: Path, tmp_path: Path) -> None:
    run = lint("fixtures/tag", "--quiet", "--json", str(tmp_path / "out.json"), jar=jar)
    assert run.returncode == 1, run.stderr
    produced = json.loads((tmp_path / "out.json").read_text(encoding="utf-8"))
    assert produced == json.loads((TAG / "expected.json").read_text(encoding="utf-8"))
