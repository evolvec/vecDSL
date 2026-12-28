"""Values of TypeScript/JavaScript and Java literals with their position maps (EMBEDDING.md, section 3)."""

from __future__ import annotations

from dataclasses import dataclass

from .fragment import FragmentBuilder
from .lex_clike import Kind, Token

_JS_SIMPLE = {"b": "\b", "f": "\f", "n": "\n", "r": "\r", "t": "\t", "v": "\v"}
_JAVA_SIMPLE = {"b": "\b", "s": " ", "t": "\t", "n": "\n", "f": "\f", "r": "\r", '"': '"', "'": "'", "\\": "\\"}
_HEX = set("0123456789abcdefABCDEF")


@dataclass
class _Item:
    char: str
    start: int
    end: int
    copy: bool


def _js_escape(text: str, i: int, limit: int, out: FragmentBuilder) -> int:
    nxt = text[i + 1] if i + 1 < limit else ""
    if nxt in ("\n", " ", " "):
        return i + 2
    if nxt == "\r":
        return i + 3 if text[i + 2:i + 3] == "\n" else i + 2
    if nxt in _JS_SIMPLE:
        out.produced(_JS_SIMPLE[nxt], i, i + 2)
        return i + 2
    if nxt == "0" and not text[i + 2:i + 3].isdigit():
        out.produced("\0", i, i + 2)
        return i + 2
    if nxt == "x" and len(text[i + 2:i + 4]) == 2 and set(text[i + 2:i + 4]) <= _HEX:
        out.produced(chr(int(text[i + 2:i + 4], 16)), i, i + 4)
        return i + 4
    if nxt == "u":
        if text[i + 2:i + 3] == "{":
            close = text.find("}", i + 3)
            if close > 0 and set(text[i + 3:close]) <= _HEX and close > i + 3:
                out.produced(chr(int(text[i + 3:close], 16)), i, close + 1)
                return close + 1
        elif len(text[i + 2:i + 6]) == 4 and set(text[i + 2:i + 6]) <= _HEX:
            code = int(text[i + 2:i + 6], 16)
            end = i + 6
            if 0xD800 <= code < 0xDC00 and text[end:end + 2] == "\\u" and set(text[end + 2:end + 6]) <= _HEX \
                    and len(text[end + 2:end + 6]) == 4 and 0xDC00 <= int(text[end + 2:end + 6], 16) < 0xE000:
                low = int(text[end + 2:end + 6], 16)
                out.produced(chr(0x10000 + ((code - 0xD800) << 10) + (low - 0xDC00)), i, end + 6)
                return end + 6
            out.produced(chr(code), i, end)
            return end
    if nxt:
        out.produced(nxt, i, i + 2)
        return i + 2
    return i + 1


def _js_text(text: str, start: int, end: int, out: FragmentBuilder, template: bool) -> None:
    i = start
    while i < end:
        ch = text[i]
        if ch == "\\":
            i = _js_escape(text, i, end, out)
        elif template and ch == "\r":
            stop = i + 2 if text[i + 1:i + 2] == "\n" else i + 1
            out.produced("\n", i, stop)
            i = stop
        else:
            out.copy(ch, i)
            i += 1


def decode_js(text: str, token: Token, out: FragmentBuilder) -> int:
    """Decodes a TypeScript/JavaScript string or template token; returns the offset of its closing delimiter."""
    if token.kind == Kind.STRING:
        _js_text(text, token.start + 1, token.end - 1, out, False)
        return token.end - 1
    for index, (a, b) in enumerate(token.parts):
        _js_text(text, a, b, out, True)
        if index < len(token.exprs):
            out.placeholder(*token.exprs[index])
    return token.end - 1


def _java_unicode(text: str, i: int) -> tuple[str, int] | None:
    """A Java Unicode escape at `i` (`\\u`, `\\uu`, ... and four hex digits): its character and end."""
    j = i + 1
    while j < len(text) and text[j] == "u":
        j += 1
    if j > i + 1 and len(text[j:j + 4]) == 4 and set(text[j:j + 4]) <= _HEX:
        return chr(int(text[j:j + 4], 16)), j + 4
    return None


def _java_escapes(items: list[_Item], out: FragmentBuilder) -> None:
    i = 0
    n = len(items)
    while i < n:
        item = items[i]
        if item.char != "\\" or i + 1 >= n:
            if item.copy:
                out.copy(item.char, item.start)
            else:
                out.produced(item.char, item.start, item.end)
            i += 1
            continue
        nxt = items[i + 1]
        if nxt.char == "\n":
            i += 2
            continue
        if nxt.char in _JAVA_SIMPLE:
            out.produced(_JAVA_SIMPLE[nxt.char], item.start, nxt.end)
            i += 2
            continue
        if nxt.char in "01234567":
            limit = 3 if nxt.char in "0123" else 2
            j = i + 1
            digits = ""
            while j < n and len(digits) < limit and items[j].char in "01234567":
                digits += items[j].char
                j += 1
            out.produced(chr(int(digits, 8)), item.start, items[j - 1].end)
            i = j
            continue
        out.copy("\\", item.start)
        i += 1


def _items(text: str, start: int, end: int) -> list[_Item]:
    """Characters of [start, end) with Java Unicode escapes read and line breaks normalized to LF."""
    items: list[_Item] = []
    i = start
    while i < end:
        ch = text[i]
        if ch == "\\":
            unicode = _java_unicode(text, i)
            if unicode is not None:
                items.append(_Item(unicode[0], i, unicode[1], False))
                i = unicode[1]
                continue
            items.append(_Item(ch, i, i + 1, True))
            if i + 1 < end and text[i + 1] not in "\r\n":
                items.append(_Item(text[i + 1], i + 1, i + 2, True))
                i += 2
                continue
            i += 1
            continue
        if ch == "\r":
            stop = i + 2 if text[i + 1:i + 2] == "\n" else i + 1
            items.append(_Item("\n", i, stop, False))
            i = stop
            continue
        items.append(_Item(ch, i, i + 1, True))
        i += 1
    return items


def _is_space(ch: str) -> bool:
    return ch.isspace() and ch not in "   "


def decode_java(text: str, token: Token, out: FragmentBuilder) -> int:
    """Decodes a Java string or text block token; returns the offset of its closing delimiter."""
    if token.kind == Kind.STRING:
        _java_escapes(_items(text, token.start + 1, token.end - 1), out)
        return token.end - 1
    # Text block: the content begins after the line break that follows the opening delimiter (JLS 3.10.6).
    i = token.start + 3
    while text[i] in " \t\f":
        i += 1
    i += 2 if text[i:i + 2] == "\r\n" else 1
    closing = token.end - 3
    items = _items(text, i, closing)
    lines: list[list[_Item]] = [[]]
    breaks: list[_Item] = []
    for item in items:
        if item.char == "\n":
            breaks.append(item)
            lines.append([])
        else:
            lines[-1].append(item)

    def blank(line: list[_Item]) -> bool:
        return all(_is_space(item.char) for item in line)

    def indent(line: list[_Item]) -> int:
        count = 0
        for item in line:
            if not _is_space(item.char):
                break
            count += 1
        return count

    candidates = [indent(line) for line in lines[:-1] if not blank(line)]
    candidates.append(len(lines[-1]) if blank(lines[-1]) else indent(lines[-1]))
    strip = min(candidates)
    kept: list[_Item] = []
    for index, line in enumerate(lines):
        if blank(line):
            line = []
        else:
            line = line[strip:]
            while line and _is_space(line[-1].char):
                line = line[:-1]
        kept.extend(line)
        if index < len(breaks):
            kept.append(breaks[index])
    _java_escapes(kept, out)
    return closing
