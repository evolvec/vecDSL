"""Host texts, UTF-16 offsets and line tables (EMBEDDING.md, section 5).

Python strings index code points; vecdsl check, the language server and SARIF count UTF-16 code units. A `HostText`
keeps both and converts between them.
"""

from __future__ import annotations

from bisect import bisect_right
from dataclasses import dataclass, field


def utf16_len(text: str) -> int:
    """Number of UTF-16 code units of `text`."""
    return len(text) + sum(1 for ch in text if ord(ch) > 0xFFFF)


def line_starts(text: str, *, lf_only: bool = False) -> list[int]:
    """Code point offsets where each line begins. Line breaks: LF, CR LF, CR (LF only when `lf_only`)."""
    starts = [0]
    i = 0
    n = len(text)
    while i < n:
        ch = text[i]
        if ch == "\n":
            starts.append(i + 1)
        elif ch == "\r" and not lf_only:
            if i + 1 < n and text[i + 1] == "\n":
                i += 1
            starts.append(i + 1)
        i += 1
    return starts


@dataclass
class HostText:
    """A host file's text with code point to UTF-16 conversion and a line table."""

    text: str
    _u16: list[int] = field(init=False, repr=False)
    _starts: list[int] = field(init=False, repr=False)
    _starts16: list[int] = field(init=False, repr=False)

    def __post_init__(self) -> None:
        u16 = [0] * (len(self.text) + 1)
        acc = 0
        for i, ch in enumerate(self.text):
            u16[i] = acc
            acc += 2 if ord(ch) > 0xFFFF else 1
        u16[len(self.text)] = acc
        self._u16 = u16
        self._starts = line_starts(self.text)
        self._starts16 = [u16[s] for s in self._starts]

    def u16(self, offset: int) -> int:
        """UTF-16 offset of the code point offset `offset`."""
        return self._u16[offset]

    def position(self, offset: int) -> tuple[int, int]:
        """1-based line and UTF-16 column of a code point offset."""
        line = bisect_right(self._starts, offset) - 1
        return line + 1, self._u16[offset] - self._u16[self._starts[line]] + 1

    def position16(self, offset16: int) -> tuple[int, int]:
        """1-based line and UTF-16 column of a UTF-16 offset."""
        starts16 = self._starts16
        line = bisect_right(starts16, offset16) - 1
        return line + 1, offset16 - starts16[line] + 1

    def offset_of_line_col_utf8(self, lineno: int, col_utf8: int) -> int:
        """Code point offset of a Python `ast` position (1-based line, UTF-8 byte column)."""
        start = self._starts[lineno - 1]
        end = self._starts[lineno] if lineno < len(self._starts) else len(self.text)
        line = self.text[start:end]
        return start + len(line.encode("utf-8")[:col_utf8].decode("utf-8", errors="ignore"))

    def offset_of_line_col(self, lineno: int, col: int) -> int:
        """Code point offset of a 1-based line and a 0-based code point column (the end of the text past the end)."""
        if lineno > len(self._starts):
            return len(self.text)
        return min(self._starts[lineno - 1] + col, len(self.text))
