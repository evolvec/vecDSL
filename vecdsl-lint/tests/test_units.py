"""Unit tests: markers, the guard, values of literals, the lexer, position mapping."""

from __future__ import annotations

import ast
import random
from pathlib import Path

import pytest

from vecdsl_lint import decode_python
from vecdsl_lint.extract import extract, guard, host_of, is_marker, is_suppression
from vecdsl_lint.fragment import Form, FragmentBuilder
from vecdsl_lint.lex_clike import Kind, tokenize
from vecdsl_lint.positions import HostText, utf16_len


@pytest.mark.parametrize("comment", ["# language=vecdsl", "#language=vecDSL", "// language=vecdsl",
                                     "/* language=vecdsl */", "/** language=vecdsl */", "// language=vecdsl prefix=a",
                                     "#   language=VECDSL   "])
def test_markers(comment: str) -> None:
    assert is_marker(comment)


@pytest.mark.parametrize("comment", ["# language=sql", "# language = vecdsl", "// see language=vecdsl",
                                     "/* language=vecdslx */", "# vecdsl"])
def test_not_markers(comment: str) -> None:
    assert not is_marker(comment)


@pytest.mark.parametrize("text,result", [
    ("script a", True), ("  \n script a\n", True), ("// c\n/* d */script a", True), ("script/* c */a", True),
    ("script", True), ("scripts a", False), ("SELECT script", False), ("$_interp1 script", False), ("/* x", False),
])
def test_guard(text: str, result: bool) -> None:
    assert guard(text) is result


def test_suppression_comments() -> None:
    for comment in ["# vecdsl-lint: ignore", "// vecdsl-lint:ignore (a negative test)", "/* VECDSL-LINT: IGNORE */",
                    "# noqa: E501  # vecdsl-lint: ignore"]:
        assert is_suppression(comment), comment
    for comment in ["# vecdsl-lint: ignored", "// vecdsl-lint ignore", "# language=vecdsl", "# my-vecdsl-lint:ignore"]:
        assert not is_suppression(comment), comment


def test_hosts() -> None:
    assert host_of("a/b.PY") == "python"
    assert host_of("x.tsx") == "typescript"
    assert host_of("x.cjs") == "javascript"
    assert host_of("X.java") == "java"
    assert host_of("x.vecDSL") is None
    with pytest.raises(ValueError):
        extract("", "x.txt")


def _random_literal(rng: random.Random) -> str:
    alphabet = ["a", "Z", " ", "\n", "\t", "\\", "'", '"', "{", "}", "é", "😀", "\r", "\x00", " "]
    value = "".join(rng.choice(alphabet) for _ in range(rng.randint(0, 25)))
    return repr(value) if rng.random() < 0.7 else "u" + repr(value)


def test_python_values_equal_python_itself() -> None:
    """The decoder gives every literal the value Python gives it (random literals written by repr)."""
    rng = random.Random(20261122)
    for _ in range(2000):
        source = _random_literal(rng)
        value = ast.literal_eval(source)
        builder = FragmentBuilder()
        _, parts = decode_python.decode(source, 0, len(source), builder)
        assert "".join(u.char for u in builder.units) == value, source
        assert parts == decode_python.merge([value])


@pytest.mark.parametrize("source", [
    r'"a\nb"', r"'\x41\101\u00e9\U0001F600\N{BULLET}'", '"""a\nb"""', "r'\\n'", r'"\q"', "'a' 'b'",
    "'a' \\\n 'b'", "'''x''' \"y\"", r'"line\
continued"', "'z'",
])
def test_python_value_samples(source: str) -> None:
    value = ast.literal_eval(source)
    builder = FragmentBuilder()
    decode_python.decode(source, 0, len(source), builder)
    assert "".join(u.char for u in builder.units) == value


def test_python_fstring_parts() -> None:
    source = 'f"a{x!r:>{w}}b{{c}}{d}"'
    builder = FragmentBuilder()
    _, parts = decode_python.decode(source, 0, len(source), builder)
    assert parts == ["a", None, "b{c}", None]
    assert "".join(u.char for u in builder.units) == "a$_interp1b{c}$_interp2"
    assert builder.interpolations == [3, 19]


def test_lexer_regex_and_division() -> None:
    tokens = tokenize('a = b / c / d; r = /"`/g; s = "x"', "ts")
    kinds = [(t.kind, t.text) for t in tokens if t.kind in (Kind.REGEX, Kind.STRING)]
    assert kinds == [(Kind.REGEX, '/"`/g'), (Kind.STRING, '"x"')]


def test_lexer_template_nesting() -> None:
    tokens = tokenize("x = `a${ {b: `c${d}`}.b }e`", "ts")
    template = [t for t in tokens if t.kind == Kind.TEMPLATE and not t.nested][0]
    assert template.text == "`a${ {b: `c${d}`}.b }e`"
    assert len(template.exprs) == 1
    assert any(t.kind == Kind.TEMPLATE and t.nested for t in tokens)


def test_lexer_java() -> None:
    tokens = tokenize("char c = '\"'; String s = \"\"\"\n  a \\\"\"\" b\n  \"\"\"; // x", "java")
    assert [t.kind for t in tokens if t.kind != Kind.PUNCT][:5] == [Kind.IDENT, Kind.IDENT, Kind.CHAR, Kind.IDENT,
                                                                   Kind.IDENT]
    assert any(t.kind == Kind.TEXT_BLOCK for t in tokens)
    assert tokens[-1].kind == Kind.COMMENT


def test_unlexable_files_are_vl000() -> None:
    assert [f.code for f in extract("/* never closed", "a.ts").findings] == ["VL000"]
    assert [f.code for f in extract("x = `never closed", "a.js").findings] == ["VL000"]
    assert [f.code for f in extract("def (:\n", "a.py").findings] == ["VL000"]


def test_host_text_utf16() -> None:
    host = HostText("a😀b\r\nc\rd\ne")
    assert utf16_len("a😀b") == 4
    assert host.position(2) == (1, 4)
    assert host.position(5) == (2, 1)
    assert host.position(7) == (3, 1)
    assert host.position(9) == (4, 1)
    assert host.position16(host.u16(2)) == (1, 4)


def test_map_ends_and_placeholders() -> None:
    text = 'x = f"ab{c}\\n😀d"'
    result = extract("# language=vecdsl\n" + text, "a.py")
    fragment = result.fragments[0]
    assert fragment.text == "ab$_interp1\n😀d"
    assert fragment.in_placeholder(2) and not fragment.in_placeholder(11)
    # The LF from \n maps to its backslash; its end is after the escape.
    lf = fragment.text.index("\n")
    assert fragment.host.position16(fragment.host_start16(lf)) == (2, 12)
    assert fragment.host.position16(fragment.host_end16(lf + 1)) == (2, 14)
    # Both units of the non-BMP character are copies: consecutive host columns.
    assert fragment.host.position16(fragment.host_start16(lf + 1)) == (2, 14)
    assert fragment.host.position16(fragment.host_start16(lf + 2)) == (2, 15)
    # start(n) is the closing quote.
    assert fragment.host.position16(fragment.host_start16(fragment.length16)) == (2, 17)
    assert fragment.offset16(2, 1) == lf + 1
    assert fragment.form == Form.MARKER


def test_files_with_a_bom(tmp_path: Path) -> None:
    from vecdsl_lint.check import check_file

    path = tmp_path / "bom.py"
    path.write_bytes(b"\xef\xbb\xbf# language=vecdsl\nP = 'script a'\n")
    result = check_file(path, "bom.py", None, None)
    assert result.fragments[0].literal_positions()[0] == (2, 5)
