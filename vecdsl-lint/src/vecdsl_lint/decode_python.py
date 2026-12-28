"""Values of Python string literals with their position maps (EMBEDDING.md, section 3).

The extractor finds a literal with `ast`; this module reads its source again, piece by piece, so that every character
of the value knows the host text that produced it. `ast` gives the value too, and `check_value` compares the two.
"""

from __future__ import annotations

import unicodedata
from dataclasses import dataclass

from .fragment import FragmentBuilder

_SIMPLE = {"\\": "\\", "'": "'", '"': '"', "a": "\a", "b": "\b", "f": "\f", "n": "\n", "r": "\r", "t": "\t",
           "v": "\v"}
_PREFIX = set("rRuUfFbB")


class DecodeError(Exception):
    """The source is not a Python string literal sequence this module can read."""


@dataclass
class Piece:
    prefix: str
    quote: str
    start: int
    body_start: int
    body_end: int
    end: int

    @property
    def raw(self) -> bool:
        return "r" in self.prefix.lower()

    @property
    def fstring(self) -> bool:
        return "f" in self.prefix.lower()

    @property
    def bytes(self) -> bool:
        return "b" in self.prefix.lower()


def _skip_between(text: str, i: int, end: int) -> int:
    """Skips whitespace, line breaks, backslash continuations and comments between implicitly concatenated pieces."""
    while i < end:
        ch = text[i]
        if ch in " \t\f\r\n":
            i += 1
        elif ch == "\\" and i + 1 < end and text[i + 1] in "\r\n":
            i += 2
        elif ch == "#":
            while i < end and text[i] not in "\r\n":
                i += 1
        else:
            break
    return i


def string_start(text: str, i: int) -> tuple[str, str] | None:
    """Prefix and quote of a string literal beginning at `i`, or None."""
    j = i
    while j < len(text) and j - i < 2 and text[j] in _PREFIX:
        j += 1
    if j < len(text) and text[j] in "'\"":
        prefix = text[i:j]
        if len(prefix) == 2 and prefix.lower() not in ("rf", "fr", "rb", "br"):
            return None
        quote = text[j] * 3 if text[j:j + 3] == text[j] * 3 else text[j]
        return prefix, quote
    return None


def scan_piece(text: str, i: int) -> Piece:
    """The string literal beginning at `i` (its prefix included)."""
    found = string_start(text, i)
    if found is None:
        raise DecodeError(f"no string literal at offset {i}")
    prefix, quote = found
    body = i + len(prefix) + len(quote)
    j = body
    fstr = "f" in prefix.lower()
    n = len(text)
    while j < n:
        ch = text[j]
        if ch == "\\":
            j += 2
            continue
        if fstr and ch == "{":
            if text[j + 1:j + 2] == "{":
                j += 2
                continue
            j = field_end(text, j) + 1
            continue
        if text.startswith(quote, j):
            return Piece(prefix, quote, i, body, j, j + len(quote))
        if len(quote) == 1 and ch in "\r\n":
            break
        j += 1
    raise DecodeError(f"unterminated string literal at offset {i}")


def field_end(text: str, i: int) -> int:
    """Offset of the `}` that closes the f-string replacement field opened at `i`."""
    depth = 0
    j = i + 1
    n = len(text)
    while j < n:
        ch = text[j]
        found = string_start(text, j) if ch in "'\"rRuUfFbB" else None
        if found is not None and (ch in "'\"" or not (j > 0 and (text[j - 1].isalnum() or text[j - 1] == "_"))):
            j = scan_piece(text, j).end
            continue
        if ch in "([{":
            depth += 1
        elif ch in ")]}":
            if depth == 0:
                if ch == "}":
                    return j
                raise DecodeError(f"unbalanced replacement field at offset {i}")
            depth -= 1
        j += 1
    raise DecodeError(f"unterminated replacement field at offset {i}")


def scan_pieces(text: str, start: int, end: int) -> list[Piece]:
    """The pieces of an implicitly concatenated literal spanning [start, end)."""
    pieces: list[Piece] = []
    i = start
    while True:
        i = _skip_between(text, i, end)
        if i >= end:
            break
        piece = scan_piece(text, i)
        if piece.end > end:
            raise DecodeError(f"literal at offset {i} runs past offset {end}")
        pieces.append(piece)
        i = piece.end
    if not pieces:
        raise DecodeError(f"no string literal at offset {start}")
    return pieces


def _escape(text: str, i: int, out: FragmentBuilder) -> int:
    """Decodes the escape at `i` (a backslash) into `out`; returns the offset after it."""
    nxt = text[i + 1] if i + 1 < len(text) else ""
    if nxt == "\n":
        return i + 2
    if nxt == "\r":
        return i + 3 if text[i + 2:i + 3] == "\n" else i + 2
    if nxt in _SIMPLE:
        out.produced(_SIMPLE[nxt], i, i + 2)
        return i + 2
    if nxt in "01234567":
        j = i + 1
        while j < len(text) and j < i + 4 and text[j] in "01234567":
            j += 1
        out.produced(chr(int(text[i + 1:j], 8)), i, j)
        return j
    for letter, width in (("x", 2), ("u", 4), ("U", 8)):
        if nxt == letter:
            digits = text[i + 2:i + 2 + width]
            if len(digits) == width and all(c in "0123456789abcdefABCDEF" for c in digits):
                out.produced(chr(int(digits, 16)), i, i + 2 + width)
                return i + 2 + width
            raise DecodeError(f"bad \\{letter} escape at offset {i}")
    if nxt == "N" and text[i + 2:i + 3] == "{":
        close = text.find("}", i + 3)
        if close < 0:
            raise DecodeError(f"bad \\N escape at offset {i}")
        out.produced(unicodedata.lookup(text[i + 3:close]), i, close + 1)
        return close + 1
    out.copy("\\", i)
    return i + 1


def _line_break(text: str, i: int, out: FragmentBuilder) -> int:
    if text[i] == "\r":
        end = i + 2 if text[i + 1:i + 2] == "\n" else i + 1
        out.produced("\n", i, end)
        return end
    out.copy("\n", i)
    return i + 1


def decode_piece(text: str, piece: Piece, out: FragmentBuilder) -> list[str | None]:
    """Decodes one piece into `out`; returns its parts (text, or None for a replacement field)."""
    parts: list[str | None] = []
    i = piece.body_start
    mark = len(out.units)
    while i < piece.body_end:
        ch = text[i]
        if piece.fstring and ch in "{}":
            if text[i + 1:i + 2] == ch:
                out.produced(ch, i, i + 2)
                i += 2
                continue
            if ch == "{":
                close = field_end(text, i)
                parts.append("".join(u.char for u in out.units[mark:]))
                parts.append(None)
                out.placeholder(i, close + 1)
                mark = len(out.units)
                i = close + 1
                continue
        if ch == "\\" and not piece.raw:
            i = _escape(text, i, out)
            continue
        if ch == "\\" and piece.raw and i + 1 < piece.body_end:
            out.copy("\\", i)
            i += 1
            if text[i] in "\r\n":
                i = _line_break(text, i, out)
            else:
                out.copy(text[i], i)
                i += 1
            continue
        if ch in "\r\n":
            i = _line_break(text, i, out)
            continue
        out.copy(ch, i)
        i += 1
    parts.append("".join(u.char for u in out.units[mark:]))
    return parts


def merge(parts: list[str | None]) -> list[str | None]:
    """Adjacent texts joined, empty texts dropped: the shape `check_value` compares."""
    merged: list[str | None] = []
    for part in parts:
        if part is None:
            merged.append(None)
        elif part:
            if merged and merged[-1] is not None:
                merged[-1] = str(merged[-1]) + part
            else:
                merged.append(part)
    return merged


def decode(text: str, start: int, end: int, out: FragmentBuilder) -> tuple[list[Piece], list[str | None]]:
    """Decodes the literal spanning [start, end) into `out`; returns its pieces and merged parts."""
    pieces = scan_pieces(text, start, end)
    parts: list[str | None] = []
    for piece in pieces:
        if piece.bytes:
            raise DecodeError("bytes literal")
        parts.extend(decode_piece(text, piece, out))
    return pieces, merge(parts)
