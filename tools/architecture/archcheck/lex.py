"""A small lexer for TypeScript and Java source: masks comments and string contents so that the rule checks and the
metrics see code only, with every offset and line number unchanged.

`scan(text, lang)` returns a `Masked` with
- `code`: the text with comments replaced by spaces and the characters inside string, template and regex literals
  replaced by `_` (newlines are kept everywhere, so line numbers do not move);
- `strings`: every literal as (start, end, value), start and end the offsets of the delimiters;
- `comment_lines`: the line numbers (1-based) that hold only a comment;
- `code_lines`: the line numbers that hold at least one character of code.

TypeScript: single, double and template literals (with `${...}` holes, which are code), regex literals after an operator
or keyword, line and block comments. Java: string, char and text-block literals, line and block comments.
"""

from __future__ import annotations

from dataclasses import dataclass, field

_REGEX_AFTER = set("(,=:[!&|?{};+-*%<>~^") | {""}
_REGEX_KEYWORDS = {"return", "typeof", "case", "do", "else", "in", "of", "new", "delete", "void", "throw", "yield",
                   "await", "instanceof"}


@dataclass
class Masked:
    text: str
    code: str
    strings: list[tuple[int, int, str]] = field(default_factory=list)
    comment_lines: set[int] = field(default_factory=set)
    code_lines: set[int] = field(default_factory=set)

    def line_of(self, offset: int) -> int:
        return self.text.count("\n", 0, offset) + 1

    def string_at(self, offset: int) -> str | None:
        """The value of the literal whose opening delimiter is at offset, or None."""
        for start, _end, value in self.strings:
            if start == offset:
                return value
        return None

    def strings_between(self, start: int, end: int) -> list[str]:
        return [value for s, e, value in self.strings if s >= start and e <= end]


def scan(text: str, lang: str) -> Masked:
    if lang not in ("ts", "java"):
        raise ValueError(lang)
    out = list(text)
    strings: list[tuple[int, int, str]] = []
    n = len(text)
    i = 0
    last_token = ""  # the last significant token (an identifier, a keyword or a punctuation character)
    template_stack: list[int] = []  # brace depth at each open `${` of a template literal
    depth = 0
    comment_spans: list[tuple[int, int]] = []

    def blank(a: int, b: int, filler: str) -> None:
        for k in range(a, b):
            if out[k] != "\n":
                out[k] = filler

    def read_template(start: int) -> int:
        """From just after a backtick (or a `}` that closes a hole) to the next backtick or `${`; returns the index after
        the closing delimiter and records the literal part."""
        k = start
        while k < n:
            c = text[k]
            if c == "\\":
                k += 2
                continue
            if c == "`":
                blank(start, k, "_")
                strings.append((start - 1, k + 1, text[start:k]))
                return k + 1
            if c == "$" and k + 1 < n and text[k + 1] == "{":
                blank(start, k + 2, "_")  # the hole's own `${` is not a code brace
                strings.append((start - 1, k + 2, text[start:k]))
                template_stack.append(depth)
                return -(k + 2)  # negative: a hole opened at k + 2
            k += 1
        blank(start, n, "_")
        return n

    while i < n:
        c = text[i]
        nxt = text[i + 1] if i + 1 < n else ""
        if c in " \t\r\n":
            i += 1
            continue
        if c == "/" and nxt == "/":
            j = text.find("\n", i)
            j = n if j < 0 else j
            blank(i, j, " ")
            comment_spans.append((i, j))
            i = j
            continue
        if c == "/" and nxt == "*":
            j = text.find("*/", i + 2)
            j = n if j < 0 else j + 2
            blank(i, j, " ")
            comment_spans.append((i, j))
            i = j
            continue
        if lang == "java" and text.startswith('"""', i):
            j = text.find('"""', i + 3)
            while j > 0 and text[j - 1] == "\\":
                j = text.find('"""', j + 1)
            j = n if j < 0 else j
            blank(i + 3, j, "_")
            strings.append((i, j + 3, text[i + 3:j]))
            i = j + 3
            last_token = "S"
            continue
        if c in "\"'":
            j = i + 1
            while j < n and text[j] != c and text[j] != "\n":
                j += 2 if text[j] == "\\" else 1
            blank(i + 1, min(j, n), "_")
            strings.append((i, j + 1, _unescape(text[i + 1:j])))
            i = j + 1
            last_token = "S"
            continue
        if lang == "ts" and c == "`":
            r = read_template(i + 1)
            if r < 0:
                i = -r
                last_token = "{"
            else:
                i = r
                last_token = "S"
            continue
        if lang == "ts" and c == "}" and template_stack and template_stack[-1] == depth:
            template_stack.pop()
            out[i] = "_"  # nor is the `}` that closes it
            r = read_template(i + 1)
            if r < 0:
                i = -r
                last_token = "{"
            else:
                i = r
                last_token = "S"
            continue
        if lang == "ts" and c == "/" and (last_token in _REGEX_AFTER or last_token in _REGEX_KEYWORDS):
            j = i + 1
            in_class = False
            while j < n and text[j] != "\n":
                ch = text[j]
                if ch == "\\":
                    j += 2
                    continue
                if ch == "[":
                    in_class = True
                elif ch == "]":
                    in_class = False
                elif ch == "/" and not in_class:
                    break
                j += 1
            blank(i + 1, j, "_")
            strings.append((i, j + 1, text[i + 1:j]))
            j += 1
            while j < n and (text[j].isalpha()):
                j += 1
            i = j
            last_token = "S"
            continue
        if c.isalpha() or c in "_$":
            j = i + 1
            while j < n and (text[j].isalnum() or text[j] in "_$"):
                j += 1
            last_token = text[i:j]
            i = j
            continue
        if c.isdigit():
            j = i + 1
            while j < n and (text[j].isalnum() or text[j] in "._"):
                j += 1
            last_token = "N"
            i = j
            continue
        if c == "{":
            depth += 1
        elif c == "}":
            depth -= 1
        last_token = c if not (c == ")" or c == "]") else ")"
        i += 1

    code = "".join(out)
    masked = Masked(text, code, strings)
    for number, line in enumerate(code.split("\n"), start=1):
        if line.strip():
            masked.code_lines.add(number)
    original = text.split("\n")
    for number, line in enumerate(original, start=1):
        if line.strip() and number not in masked.code_lines:
            masked.comment_lines.add(number)
    return masked


def _unescape(raw: str) -> str:
    if "\\" not in raw:
        return raw
    out: list[str] = []
    k = 0
    while k < len(raw):
        if raw[k] == "\\" and k + 1 < len(raw):
            out.append({"n": "\n", "t": "\t", "r": "\r"}.get(raw[k + 1], raw[k + 1]))
            k += 2
        else:
            out.append(raw[k])
            k += 1
    return "".join(out)


def matching_brace(code: str, open_at: int) -> int:
    """The offset of the brace that closes the one at open_at (in masked code), or len(code)."""
    pairs = {"{": "}", "(": ")", "[": "]"}
    opener = code[open_at]
    closer = pairs[opener]
    level = 0
    for k in range(open_at, len(code)):
        ch = code[k]
        if ch == opener:
            level += 1
        elif ch == closer:
            level -= 1
            if level == 0:
                return k
    return len(code)
