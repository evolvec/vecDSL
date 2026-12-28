"""Round trip, the evidence for "one IR, three entry points" (BUILDERS.md, section 9):

    text -> vecdsl ir -> ir2builder -> run the Python -> to_ir()

must give the parsed program (canonical JSON, `$norm` excluded because the toolchain derives it, spans and literals
excluded because they are outside `program`, as the IR hash excludes them), and the toolchain, given the builder's
document, must give the IR hash `vecdsl ir --hash` gives for the text. The CLI hashes a text file only, so the hash
of the builder document is asked from `vecdsl serve` (`prepare` with an IR document), which validates it as text;
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from conftest import EXAMPLES, SAMPLE_NAMES, STRESS, Parsed, Toolchain, run_module, target_of
from vecdsl_builder import BuilderError, Count, Script, ir2builder
from vecdsl_builder.canonical import ir_hash, program_identity


@pytest.mark.parametrize("style", ["short", "nodes"])
@pytest.mark.parametrize("name", SAMPLE_NAMES)
def test_round_trip(name: str, style: str, parsed: dict[str, Parsed], toolchain: Toolchain, tmp_path: Path) -> None:
    text_ir = parsed[name].ir
    module = tmp_path / f"{name}_{style}.py"
    module.write_text(ir2builder.to_source(text_ir, style=style), encoding="utf-8")
    program = run_module(module)
    assert isinstance(program, Script)
    document = program.to_ir(validate=True)  # also valid against the IR JSON Schema
    assert document["vecdsl-ir"] == "1.1" and document["spans"] == {} and document["literals"] == {}
    assert program_identity(document) == program_identity(text_ir)
    assert ir_hash(text_ir) == parsed[name].hash  # the Python canonical form equals Canonical.java
    answer = toolchain.request("prepare", {"target": target_of(name), "ir": document})
    assert [d for d in answer["diagnostics"] if d["severity"] == "error"] == []
    assert answer["irHash"] == parsed[name].hash


@pytest.mark.parametrize("name", SAMPLE_NAMES)
def test_committed_example_is_current_and_builds_the_sample(name: str, parsed: dict[str, Parsed]) -> None:
    path = EXAMPLES / f"{name}.py"
    expected = ir2builder.to_source(parsed[name].ir, style="short",
                                    title=f"{name}: org.ftn.vecDSL.tests/samples/{name}.vecDSL as builder code")
    assert path.read_text(encoding="utf-8") == expected, f"regenerate: python builders/tests/regen_examples.py"
    assert program_identity(run_module(path).to_ir()) == program_identity(parsed[name].ir)


def _stress() -> tuple[str, Script]:
    built = Script(name="stress", description="tab\t and quote", methods=[Count(name="n", collection="items")])
    return STRESS.read_text(encoding="utf-8"), built


def test_stress_program_is_refused_from_both_entry_points(toolchain: Toolchain) -> None:
    """The 29th program, vecdsl-lint's stress text, is not a program: its `count in items` does not resolve, so
    `vecdsl ir` gives a diagnostics document and there is no IR to translate. Its round trip is the error side of
    the claim: the builder form of the same statement, with the same strings, is refused for the same reference.
    The toolchain refuses the two in different shapes today: the text with the linking diagnostic, the IR document
    with JSON-RPC -32602 from its IR reader, before validation."""
    text, built = _stress()
    from_text = toolchain.request("prepare", {"target": "duckdb", "text": text})
    assert from_text["ir"] is None
    assert [(d["severity"], d["code"], d["message"]) for d in from_text["diagnostics"]] == [
        ("error", "org.eclipse.xtext.diagnostics.Diagnostic.Linking",
         "Couldn't resolve reference to VectorCollection 'items'.")]
    with pytest.raises(RuntimeError, match=r"IR reference 'items' does not name exactly one VectorCollection"):
        toolchain.request("prepare", {"target": "duckdb", "ir": built.to_ir()})


def test_stress_program_gives_the_same_prepare_error() -> None:
    """The same in the VDBC core: `PrepareError` VV001 with the linking message for both entry points. Passes with
    the core change (the IR reader's refusal of an unresolved reference becomes VV001); without it
    the core reports VI000 for the builder document."""
    vdbc = pytest.importorskip("vecdsl.vdbc")
    text, built = _stress()
    shapes = []
    for prepare in (lambda c: c.prepare(text), lambda c: c.prepare_ir(built.to_ir())):
        connection = vdbc._core_connection("duckdb")
        try:
            with pytest.raises(vdbc.Error) as caught:
                prepare(connection)
        finally:
            connection.close()
        shapes.append((type(caught.value).__name__, caught.value.code,
                       [(d.code, d.detail, d.message) for d in caught.value.diagnostics]))
    if shapes[1][1] == "VI000" and not hasattr(vdbc, "prepare_ir"):
        pytest.xfail("needs the unresolved-reference rule in the core: " + repr(shapes[1]))
    assert shapes[0] == shapes[1] == ("PrepareError", "VV001", [
        ("VV001", "org.eclipse.xtext.diagnostics.Diagnostic.Linking",
         "Couldn't resolve reference to VectorCollection 'items'.")])


def test_strings_survive_ir2builder(tmp_path: Path) -> None:
    """The stress text's string content (non-ASCII, emoji, backslash, quotes, tab, newline, `${x}`, triple quotes)
    through ir2builder and back."""
    tricky = 'café 😀 \\ "q" \'s\' \t\n `ticks` ${x} """ end'
    program = Script(name="stress", description=tricky, methods=[Count(name="n", collection="items")])
    module = tmp_path / "stress_strings.py"
    module.write_text(ir2builder.to_source(program.to_ir()), encoding="utf-8")
    again = run_module(module)
    assert again == program and again.description == tricky
    assert json.loads(json.dumps(again.to_ir())) == program.to_ir()


def test_a_diagnostics_document_is_refused_by_ir2builder() -> None:
    with pytest.raises(ValueError, match="no member 'program'"):
        ir2builder.to_source({"vecdsl-ir": "1.1", "diagnostics": []})


def test_runtime_checks_name_the_field() -> None:
    with pytest.raises(BuilderError, match=r"Count\.collection: expected a qualified name"):
        Count(collection="a..b")
