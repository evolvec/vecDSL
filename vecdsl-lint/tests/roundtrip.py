"""Generated round trip (acceptance, item 2): every program of the corpus wrapped in each detection form of each host.

For each (program, form) the generator writes a host file whose literal encodes the program and records, for every
character of the program, the host offset of the text that encodes it. The tests then check that extraction gives the
program back byte for byte and that each diagnostic lands on the host position the generator recorded.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
STRESS = Path(__file__).resolve().parent / "data" / "stress.vecDSL"


def corpus() -> list[Path]:
    samples = sorted((REPO / "org.ftn.vecDSL.tests" / "samples").glob("*.vecDSL"))
    negative = sorted((REPO / "spec" / "negative").glob("*.vecDSL"))
    return samples + negative + [STRESS]


def read_program(path: Path) -> str:
    return path.read_bytes().decode("utf-8")


@dataclass
class Wrapped:
    name: str
    host: str
    suffix: str
    text: str
    form: str
    positions: list[int]  # host code point offset of each program code point (its first host character)
    closing: int  # host code point offset of the closing delimiter


Encoder = Callable[[str], tuple[str, list[int]]]


def _escaping(program: str, escapes: dict[str, str], open_: str, close: str) -> tuple[str, list[int]]:
    out = [open_]
    positions = []
    at = len(open_)
    for ch in program:
        piece = escapes.get(ch, ch)
        positions.append(at)
        out.append(piece)
        at += len(piece)
    out.append(close)
    return "".join(out), positions


def py_triple(program: str) -> tuple[str, list[int]]:
    escapes = {"\\": "\\\\", '"': '\\"', "\r": "\\r"}
    return _escaping(program, escapes, '"""', '"""')


def py_single(program: str) -> tuple[str, list[int]]:
    escapes = {"\\": "\\\\", '"': '\\"', "\r": "\\r", "\n": "\\n", "\t": "\\t"}
    return _escaping(program, escapes, '"', '"')


def py_fstring(program: str) -> tuple[str, list[int]]:
    escapes = {"\\": "\\\\", "'": "\\'", "\r": "\\r", "{": "{{", "}": "}}"}
    return _escaping(program, escapes, "f'''", "'''")


def js_template(program: str) -> tuple[str, list[int]]:
    escapes = {"\\": "\\\\", "`": "\\`", "$": "\\$", "\r": "\\r"}
    return _escaping(program, escapes, "`", "`")


def js_double(program: str) -> tuple[str, list[int]]:
    escapes = {"\\": "\\\\", '"': '\\"', "\r": "\\r", "\n": "\\n", " ": "\\u2028", " ": "\\u2029"}
    return _escaping(program, escapes, '"', '"')


def js_single(program: str) -> tuple[str, list[int]]:
    escapes = {"\\": "\\\\", "'": "\\'", "\r": "\\r", "\n": "\\n", " ": "\\u2028", " ": "\\u2029"}
    return _escaping(program, escapes, "'", "'")


def java_string(program: str) -> tuple[str, list[int]]:
    escapes = {"\\": "\\\\", '"': '\\"', "\r": "\\r", "\n": "\\n"}
    return _escaping(program, escapes, '"', '"')


def java_text_block(program: str, indent: str = "        ", newline: str = "\n") -> tuple[str, list[int]]:
    """A text block whose value is the program: indentation added and stripped again, trailing blanks escaped."""
    out = ['"""', newline, indent]
    positions: list[int] = []
    at = 3 + len(newline) + len(indent)
    lines = program.split("\n")
    for number, line in enumerate(lines):
        # Map each program character to its encoded position.
        encoded: list[str] = []
        for ch in line:
            if ch == "\\":
                encoded.append("\\\\")
            elif ch == "\r":
                encoded.append("\\r")
            elif ch == '"':
                encoded.append('\\"')
            else:
                encoded.append(ch)
        # Trailing blanks would be stripped: escape the last one (\s for a space, \t for a tab).
        if encoded and encoded[-1] in (" ", "\t"):
            encoded[-1] = "\\s" if encoded[-1] == " " else "\\t"
        for piece in encoded:
            positions.append(at)
            out.append(piece)
            at += len(piece)
        if number < len(lines) - 1:
            positions.append(at)  # the LF of the value comes from the host line break
            out.append(newline)
            at += len(newline)
            out.append(indent)
            at += len(indent)
    out.append('"""')
    return "".join(out), positions


@dataclass
class Form:
    name: str
    host: str
    suffix: str
    form: str
    head: str
    tail: str
    encode: Encoder


def _forms() -> list[Form]:
    py_import = "from vecdsl import vdbc\n\n"
    ts_import = 'import { connect } from "@vecdsl/driver";\n\n'
    js_require = 'const { connect } = require("@vecdsl/driver");\n\n'
    java_import = "import org.ftn.vecdsl.vdbc.Connection;\n\nclass Wrapped {\n    Connection connection;\n"
    return [
        Form("py-marker-triple", "python", ".py", "marker", "# language=vecdsl\nPROGRAM = ", "\n", py_triple),
        Form("py-call-single", "python", ".py", "call", py_import + "statement = connection.prepare(", ")\n",
             py_single),
        Form("py-marker-fstring", "python", ".py", "marker", "x = 1\nprogram = (  # language=vecdsl\n    ", ")\n",
             py_fstring),
        Form("ts-marker-template", "typescript", ".ts", "marker", "// language=vecdsl\nconst program = ", ";\n",
             js_template),
        Form("ts-tag", "typescript", ".ts", "tag", "const program = vecdsl", ";\n", js_template),
        Form("ts-call-double", "typescript", ".ts", "call", ts_import + "await connection.prepare(", ");\n",
             js_double),
        Form("js-call-template", "javascript", ".mjs", "call", js_require + "connection.prepare(", ")\n",
             js_template),
        Form("js-marker-single", "javascript", ".js", "marker", "const p = /* language=vecdsl */ ", "\n", js_single),
        Form("java-marker-textblock", "java", ".java", "marker",
             "class Wrapped {\n    // language=vecdsl\n    String program = ", ";\n}\n", java_text_block),
        Form("java-call-string", "java", ".java", "call", java_import + "    Object p = connection.prepare(",
             ");\n}\n", java_string),
    ]


def _crlf_forms() -> list[Form]:
    def crlf_text_block(program: str) -> tuple[str, list[int]]:
        return java_text_block(program, newline="\r\n")

    def to_crlf(text: str) -> str:
        return text.replace("\n", "\r\n")

    return [
        Form("py-marker-triple-crlf", "python", ".py", "marker", to_crlf("# language=vecdsl\nPROGRAM = "), "\r\n",
             py_triple),
        Form("java-marker-textblock-crlf", "java", ".java", "marker",
             to_crlf("class Wrapped {\n    // language=vecdsl\n    String program = "), to_crlf(";\n}\n"),
             crlf_text_block),
    ]


def wrap(program: str, form: Form) -> Wrapped:
    encode = form.encode
    crlf = form.name.endswith("-crlf")
    if crlf and form.host == "python":
        # In a CRLF file a raw line break of a triple-quoted literal is CR LF in the file and LF in the value.
        literal, positions = py_triple(program)
        literal = literal.replace("\n", "\r\n")
        fixed: list[int] = []
        shift = 0
        for index, ch in enumerate(program):
            fixed.append(positions[index] + shift)
            if ch == "\n":
                shift += 1
        positions = fixed
    else:
        literal, positions = encode(program)
    base = len(form.head)
    close = 3 if literal.endswith(('"""', "\'\'\'")) else 1
    return Wrapped(form.name, form.host, form.suffix, form.head + literal + form.tail, form.form,
                   [base + p for p in positions], base + len(literal) - close)


def all_forms() -> list[Form]:
    return _forms() + _crlf_forms()
