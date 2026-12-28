"""Which literals of a host file are vecDSL (EMBEDDING.md, sections 2 to 4).

Python files are read with `ast` (literals, calls, imports, operators) and `tokenize` (marker comments and the
statements they belong to); TypeScript, JavaScript and Java with `lex_clike`.
"""

from __future__ import annotations

import ast
import io
import re
import tokenize
import warnings
from pathlib import PurePath

from . import decode_clike, decode_python, tag
from .fragment import PLACEHOLDER, Form, Fragment, FragmentBuilder
from .lex_clike import Kind, LexError, Token, tokenize as tokenize_clike
from .model import LINT_MESSAGES, Extraction, lint_finding
from .positions import HostText

HOSTS = {".py": "python", ".ts": "typescript", ".tsx": "typescript", ".mts": "typescript", ".cts": "typescript",
         ".js": "javascript", ".mjs": "javascript", ".cjs": "javascript", ".jsx": "javascript", ".java": "java"}

_MARKER = re.compile(r"language=vecdsl(?:\s+\S+=\S*)*", re.IGNORECASE)
_SUPPRESSION = re.compile(r"(?<![\w-])vecdsl-lint:\s*ignore(?![\w-])", re.IGNORECASE)
_PRIORITY = {Form.MARKER: 0, Form.TAG: 1, Form.CALL: 2}
TS_MODULE = "@vecdsl/driver"
JAVA_PACKAGE = "org.ftn.vecdsl.vdbc"
JAVA_HELPER = "org.ftn.vecdsl.vdbc.embedded.Vecdsl"
JAVA_HELPER_METHODS = ("program", "of")
PY_MODULE = "vecdsl"


def host_of(path: str | PurePath) -> str | None:
    """The host language of a file name, or None for files the tools do not read."""
    return HOSTS.get(PurePath(path).suffix.lower())


def is_marker(comment: str) -> bool:
    """Whether a comment's text (delimiters included) is a `language=vecdsl` marker (section 2.1)."""
    body = comment
    if body.startswith("#"):
        body = body[1:]
    elif body.startswith("//"):
        body = body[2:]
    elif body.startswith("/*"):
        body = body[2:-2] if body.endswith("*/") else body[2:]
        body = body.strip()
        if body.startswith("*"):
            body = body[1:]
    return _MARKER.fullmatch(body.strip()) is not None


def is_suppression(comment: str) -> bool:
    """Whether a comment (delimiters included) holds `vecdsl-lint: ignore` (section 6.1)."""
    return _SUPPRESSION.search(comment) is not None


def guard(text: str) -> bool:
    """The content guard of section 2.3: the text begins with the keyword `script`."""
    i = 0
    n = len(text)
    while i < n:
        if text[i].isspace():
            i += 1
        elif text.startswith("//", i):
            while i < n and text[i] not in "\r\n":
                i += 1
        elif text.startswith("/*", i):
            end = text.find("*/", i + 2)
            if end < 0:
                return False
            i = end + 2
        else:
            break
    if not text.startswith("script", i):
        return False
    after = text[i + 6:i + 7]
    return after == "" or after.isspace() or after == "/"


def extract(text: str, path: str | PurePath) -> Extraction:
    """The fragments and the VL findings of a host file's text (BOM already removed)."""
    host = host_of(path)
    if host is None:
        raise ValueError(f"not a host file: {path}")
    if host == "python":
        return _extract_python(text)
    return _extract_clike(text, host)


# ---------------------------------------------------------------------------------------------------------------- shared

class _Collector:
    def __init__(self, host_name: str, host: HostText) -> None:
        self.result = Extraction(host_name)
        self.host = host
        self.chosen: dict[int, tuple[Form, Fragment]] = {}
        self.suppression_lines: set[int] = set()  # 1-based lines with a `vecdsl-lint: ignore` comment

    def offer(self, fragment: Fragment) -> None:
        previous = self.chosen.get(fragment.literal_start)
        if previous is None or _PRIORITY[fragment.form] < _PRIORITY[previous[0]]:
            self.chosen[fragment.literal_start] = (fragment.form, fragment)

    def finish(self) -> Extraction:
        fragments = [entry[1] for _, entry in sorted(self.chosen.items())]
        self.result.fragments = fragments
        for index, fragment in enumerate(fragments):
            if fragment.literal_positions()[0][0] in self.suppression_lines:
                fragment.suppressed = True
                continue
            if not fragment.checked:
                start, _ = fragment.literal_positions()
                finding = lint_finding("VL003", start, self.host.position(fragment.literal_end))
                finding.fragment = index
                self.result.findings.append(finding)
                continue
            refusals = tag_refusals(fragment) if fragment.form == Form.TAG else None
            for k, offset in enumerate(fragment.interpolations):
                if refusals is None:
                    finding = lint_finding("VL001", self.host.position(offset))
                elif refusals[k] is None:
                    continue  # the tag binds it as a parameter (EMBEDDING.md, section 9)
                else:
                    finding = lint_finding("VL001", self.host.position(offset), message=(
                        f"the vecdsl tag refuses this interpolation, {tag.REASONS[refusals[k] or 'position']}: it "
                        "binds every ${...} as a parameter and only a value (Literal) position takes one"))
                    finding.severity = "error"
                finding.fragment = index
                self.result.findings.append(finding)
        self.result.findings.sort(key=lambda f: f.key())
        return self.result


def tag_refusals(fragment: Fragment) -> list[str | None]:
    """Per interpolation of a tag fragment: None when the tag binds it as a parameter, else why the tag refuses it."""
    joined = fragment.text
    for index in range(1, len(fragment.interpolations) + 1):
        joined = joined.replace(f"{PLACEHOLDER}{index}", tag.SLOT, 1)
    verdicts = tag.analyze(joined)
    return [v.refusal for v in verdicts]


# ---------------------------------------------------------------------------------------------------------------- Python

def _string_nodes(tree: ast.AST) -> list[ast.expr]:
    """Outermost str and bytes constants and f-strings (not the parts inside an f-string)."""
    found: list[ast.expr] = []

    def visit(node: ast.AST) -> None:
        if isinstance(node, ast.JoinedStr) or (isinstance(node, ast.Constant) and isinstance(node.value, (str, bytes))):
            found.append(node)
            return
        for child in ast.iter_child_nodes(node):
            visit(child)

    visit(tree)
    return found


def _ast_parts(node: ast.expr) -> list[str | None]:
    if isinstance(node, ast.Constant):
        return decode_python.merge([str(node.value)])
    assert isinstance(node, ast.JoinedStr)
    parts: list[str | None] = []
    for value in node.values:
        if isinstance(value, ast.Constant):
            parts.append(str(value.value))
        else:
            parts.append(None)
    return decode_python.merge(parts)


def _span(host: HostText, node: ast.AST) -> tuple[int, int]:
    start = host.offset_of_line_col_utf8(node.lineno, node.col_offset)  # type: ignore[attr-defined]
    end = host.offset_of_line_col_utf8(node.end_lineno, node.end_col_offset)  # type: ignore[attr-defined]
    return start, end


def _only_open_paren(text: str) -> bool:
    """Whether `text` (between a call's function and its first argument) is `(` with whitespace and comments."""
    stripped = re.sub(r"#[^\r\n]*|\\\r?\n|\s", "", text)
    return stripped == "("


def _python_imports_vdbc(tree: ast.AST) -> bool:
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            if any(a.name == PY_MODULE or a.name.startswith(PY_MODULE + ".") for a in node.names):
                return True
        elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module is not None:
            if node.module == PY_MODULE or node.module.startswith(PY_MODULE + "."):
                return True
    return False


def _extract_python(text: str) -> Extraction:
    host = HostText(text)
    out = _Collector("python", host)
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore", SyntaxWarning)  # the host's invalid escapes are the host's business
            tree = ast.parse(text)
        tokens = list(tokenize.generate_tokens(io.StringIO(text, newline=None).readline))
    except (SyntaxError, tokenize.TokenError, ValueError) as error:
        line = getattr(error, "lineno", None) or 1
        out.result.findings.append(lint_finding("VL000", (line, 1), message=f"{_msg('VL000')}: {error}"))
        return out.result

    parents: dict[ast.AST, ast.AST] = {}
    for parent in ast.walk(tree):
        for child in ast.iter_child_nodes(parent):
            parents[child] = parent
    nodes = _string_nodes(tree)
    spans = {id(node): _span(host, node) for node in nodes}

    def node_at(offset: int) -> ast.expr | None:
        for node in nodes:
            a, b = spans[id(node)]
            if a <= offset < b:
                return node
        return None

    def assembled(node: ast.expr) -> bool:
        parent = parents.get(node)
        if isinstance(parent, ast.BinOp) and isinstance(parent.op, (ast.Add, ast.Mod)):
            return True
        if isinstance(parent, ast.Attribute) and parent.attr == "format" and isinstance(parents.get(parent), ast.Call):
            return True
        return False

    def fragment(node: ast.expr, form: Form) -> Fragment | None:
        start, end = spans[id(node)]
        builder = FragmentBuilder()
        try:
            pieces, parts = decode_python.decode(text, start, end, builder)
        except decode_python.DecodeError:
            return None
        if parts != _ast_parts(node):
            return None
        last = pieces[-1]
        return builder.build(host, form, start, end, last.end - len(last.quote), checked=not assembled(node))

    out.suppression_lines.update(tok.start[0] for tok in tokens
                                 if tok.type == tokenize.COMMENT and is_suppression(tok.string))

    # Markers (tokenize: the comment, then the first string of the same statement).
    pending: tuple[int, int] | None = None  # (offset, line) of an open marker
    for tok in tokens:
        offset = host.offset_of_line_col(tok.start[0], tok.start[1])
        if tok.type == tokenize.COMMENT and is_marker(tok.string):
            if pending is not None:
                out.result.findings.append(lint_finding("VL002", host.position(pending[0])))
            pending = (offset, tok.start[0])
            continue
        if pending is None:
            continue
        if tok.type == tokenize.NEWLINE or tok.type == tokenize.ENDMARKER:
            out.result.findings.append(lint_finding("VL002", host.position(pending[0])))
            pending = None
            continue
        is_string = tok.type == tokenize.STRING or tokenize.tok_name.get(tok.type) == "FSTRING_START"
        if is_string:
            node = node_at(offset)
            made = None
            if node is not None and not (isinstance(node, ast.Constant) and isinstance(node.value, bytes)):
                made = fragment(node, Form.MARKER)
            if made is None:
                out.result.findings.append(lint_finding("VL002", host.position(pending[0])))
            else:
                out.offer(made)
            pending = None
    if pending is not None:
        out.result.findings.append(lint_finding("VL002", host.position(pending[0])))

    # prepare( in files that import vecdsl.
    if _python_imports_vdbc(tree):
        for call in ast.walk(tree):
            if not isinstance(call, ast.Call) or not call.args:
                continue
            func = call.func
            named = (isinstance(func, ast.Attribute) and func.attr == "prepare") or (
                isinstance(func, ast.Name) and func.id == "prepare")
            first = call.args[0]
            # The literal that directly follows `(`: the left operand of `+` or `%`, the receiver of `.format(...)`.
            while True:
                if isinstance(first, ast.BinOp) and isinstance(first.op, (ast.Add, ast.Mod)):
                    first = first.left
                elif isinstance(first, ast.Call) and isinstance(first.func, ast.Attribute) \
                        and first.func.attr == "format":
                    first = first.func.value
                else:
                    break
            if not named or not (isinstance(first, ast.JoinedStr) or (
                    isinstance(first, ast.Constant) and isinstance(first.value, str))):
                continue
            func_end = host.offset_of_line_col_utf8(func.end_lineno or 1, func.end_col_offset or 0)
            if not _only_open_paren(text[func_end:spans[id(first)][0]]):
                continue
            made = fragment(first, Form.CALL)
            if made is not None and guard(made.text):
                out.offer(made)
    return out.finish()


def _msg(code: str) -> str:
    return LINT_MESSAGES[code]


# ---------------------------------------------------------------------------------------------------------- TS, JS, Java

def _string_value(text: str, token: Token, lang: str) -> str:
    builder = FragmentBuilder()
    if lang == "java":
        decode_clike.decode_java(text, token, builder)
    else:
        decode_clike.decode_js(text, token, builder)
    return "".join(unit.char for unit in builder.units)


def _clike_imports_vdbc(text: str, significant: list[Token], lang: str) -> bool:
    for index, token in enumerate(significant):
        if lang == "java":
            if token.kind == Kind.IDENT and token.text in ("import", "package"):
                j = index + 1
                if j < len(significant) and significant[j].text == "static":
                    j += 1
                name = ""
                while j < len(significant) and significant[j].text not in (";",):
                    name += significant[j].text
                    j += 1
                if name == JAVA_PACKAGE or name.startswith(JAVA_PACKAGE + "."):
                    return True
        elif token.kind == Kind.STRING and not token.nested:
            value = _string_value(text, token, lang)
            if not (value == TS_MODULE or value.startswith(TS_MODULE + "/")):
                continue
            before = significant[index - 1] if index > 0 else None
            if before is not None and before.kind == Kind.IDENT and before.text in ("from", "import"):
                return True
            if before is not None and before.text == "(" and index > 1 and significant[index - 2].text in (
                    "require", "import"):
                return True
    return False


def _extract_clike(text: str, host_name: str) -> Extraction:
    host = HostText(text)
    out = _Collector(host_name, host)
    lang = "java" if host_name == "java" else "ts"
    try:
        tokens = tokenize_clike(text, lang)
    except LexError as error:
        out.result.findings.append(lint_finding("VL000", (1, 1), message=f"{_msg('VL000')}: {error}"))
        return out.result
    significant = [t for t in tokens if t.kind != Kind.COMMENT]
    index_of = {id(t): i for i, t in enumerate(significant)}
    out.suppression_lines.update(host.position(t.start)[0] for t in tokens
                                 if t.kind == Kind.COMMENT and is_suppression(t.text))

    def previous(token: Token, k: int = 1) -> Token | None:
        i = index_of[id(token)] - k
        return significant[i] if i >= 0 else None

    def following(token: Token, k: int = 1) -> Token | None:
        i = index_of[id(token)] + k
        return significant[i] if i < len(significant) else None

    def assembled(token: Token) -> bool:
        before = previous(token)
        after = following(token)
        if before is not None and before.kind == Kind.PUNCT and before.text in ("+", "+="):
            return True
        if after is not None and after.kind == Kind.PUNCT and after.text == "+":
            return True
        if lang == "java" and after is not None and after.text == ".":
            name = following(token, 2)
            if name is not None and name.text == "formatted":
                return True
        return False

    def fragment(token: Token, form: Form) -> Fragment:
        builder = FragmentBuilder()
        if lang == "java":
            closing = decode_clike.decode_java(text, token, builder)
        else:
            closing = decode_clike.decode_js(text, token, builder)
        return builder.build(host, form, token.start, token.end, closing, checked=not assembled(token))
    for position, token in enumerate(tokens):
        if token.kind != Kind.COMMENT or not is_marker(token.text):
            continue
        bound: Token | None = None
        for later in tokens[position + 1:]:
            if later.kind == Kind.COMMENT:
                if is_marker(later.text):
                    break
                continue
            if later.kind == Kind.PUNCT and later.text in (";", "{", "}"):
                break
            if later.kind in (Kind.STRING, Kind.TEMPLATE, Kind.TEXT_BLOCK):
                bound = later if later.is_literal else None
                break
        if bound is None:
            out.result.findings.append(lint_finding("VL002", host.position(token.start)))
        else:
            out.offer(fragment(bound, Form.MARKER))

    # Tagged templates.
    if lang == "ts":
        for token in significant:
            if token.kind != Kind.TEMPLATE:
                continue
            tag = previous(token)
            if tag is None or tag.kind != Kind.IDENT or tag.text != "vecdsl":
                continue
            before = previous(tag)
            if before is not None and before.text in (".", "?."):
                continue
            out.offer(fragment(token, Form.TAG))

    # prepare( in files that import VDBC; in Java also the embedded helper, Vecdsl.program( and Vecdsl.of( (or the
    # methods imported statically), whose first argument is the program (EMBEDDING.md, section 10).
    if _clike_imports_vdbc(text, significant, lang):
        helper = _java_static_helper_imports(significant) if lang == "java" else set()
        for token in significant:
            if token.kind != Kind.IDENT:
                continue
            if token.text != "prepare":
                if lang != "java" or token.text not in JAVA_HELPER_METHODS:
                    continue
                dot = previous(token)
                owner = previous(token, 2)
                qualified = dot is not None and dot.text == "." and owner is not None and owner.text == "Vecdsl"
                if not qualified and not (token.text in helper and (dot is None or dot.text != ".")):
                    continue
            paren = following(token)
            literal = following(token, 2)
            if paren is None or paren.text != "(" or literal is None or not literal.is_literal:
                continue
            made = fragment(literal, Form.CALL)
            if guard(made.text):
                out.offer(made)
    return out.finish()


def _java_static_helper_imports(significant: list[Token]) -> set[str]:
    """The helper's methods a Java file imports statically (`import static ...Vecdsl.program;` or `...Vecdsl.*;`)."""
    found: set[str] = set()
    for index, token in enumerate(significant):
        if token.kind != Kind.IDENT or token.text != "import":
            continue
        if index + 1 >= len(significant) or significant[index + 1].text != "static":
            continue
        name = ""
        j = index + 2
        while j < len(significant) and significant[j].text != ";":
            name += significant[j].text
            j += 1
        if name == JAVA_HELPER + ".*":
            found.update(JAVA_HELPER_METHODS)
        elif name.startswith(JAVA_HELPER + ".") and name[len(JAVA_HELPER) + 1:] in JAVA_HELPER_METHODS:
            found.add(name[len(JAVA_HELPER) + 1:])
    return found
