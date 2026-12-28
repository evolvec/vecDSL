"""Fragments and their position maps (EMBEDDING.md, sections 4 and 5)."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum

from .positions import HostText, line_starts

PLACEHOLDER = "$_interp"


class Form(str, Enum):
    """How a literal was classified as vecDSL (EMBEDDING.md, section 2)."""

    MARKER = "marker"
    TAG = "tag"
    CALL = "call"


@dataclass
class Unit:
    """One code point of a fragment and the host text that produced it (code point offsets)."""

    char: str
    start: int
    end: int
    copy: bool


class FragmentBuilder:
    """Collects the code points of a fragment's text with the host offsets that produced them."""

    def __init__(self) -> None:
        self.units: list[Unit] = []
        self.interpolations: list[int] = []

    def copy(self, char: str, host: int) -> None:
        """A character written as itself in the host file."""
        self.units.append(Unit(char, host, host + 1, True))

    def produced(self, text: str, start: int, end: int) -> None:
        """Characters produced by host text [start, end): an escape, a normalized line break."""
        for char in text:
            self.units.append(Unit(char, start, end, False))

    def placeholder(self, start: int, end: int) -> None:
        """An interpolation at host text [start, end)."""
        self.interpolations.append(start)
        self.produced(f"{PLACEHOLDER}{len(self.interpolations)}", start, end)

    def build(self, host: HostText, form: Form, literal_start: int, literal_end: int, closing: int,
              *, checked: bool = True) -> Fragment:
        """The fragment; `closing` is the offset of the closing delimiter of the last piece (start(n))."""
        return Fragment(host, form, literal_start, literal_end, closing, list(self.units), list(self.interpolations),
                        checked)


@dataclass
class Fragment:
    """A literal classified as vecDSL, with its text and the map of section 5."""

    host: HostText
    form: Form
    literal_start: int
    literal_end: int
    closing: int
    units: list[Unit]
    interpolations: list[int]
    checked: bool = True
    suppressed: bool = False  # a `vecdsl-lint: ignore` comment on the literal's first line (EMBEDDING.md, 6.1)
    _starts16: list[int] = field(init=False, repr=False)
    _ends16: list[int] = field(init=False, repr=False)
    _text: str = field(init=False, repr=False)
    _line_starts16: list[int] = field(init=False, repr=False)
    _holes16: list[tuple[int, int]] = field(init=False, repr=False)

    def __post_init__(self) -> None:
        starts: list[int] = []
        ends: list[int] = []
        for unit in self.units:
            width = 2 if ord(unit.char) > 0xFFFF else 1
            base = self.host.u16(unit.start)
            for k in range(width):
                if unit.copy:
                    starts.append(base + k)
                    ends.append(base + k + 1)
                else:
                    starts.append(base)
                    ends.append(self.host.u16(unit.end))
        starts.append(self.host.u16(self.closing))
        self._starts16 = starts
        self._ends16 = ends
        self._text = "".join(unit.char for unit in self.units)
        u16 = 0
        cp_to_u16 = []
        for ch in self._text:
            cp_to_u16.append(u16)
            u16 += 2 if ord(ch) > 0xFFFF else 1
        cp_to_u16.append(u16)
        self._line_starts16 = [cp_to_u16[s] for s in line_starts(self._text, lf_only=True)]
        holes: list[tuple[int, int]] = []
        pos = 0
        for index in range(1, len(self.interpolations) + 1):
            name = f"{PLACEHOLDER}{index}"
            at = self._text.find(name, pos)
            holes.append((cp_to_u16[at], cp_to_u16[at + len(name)]))
            pos = at + len(name)
        self._holes16 = holes

    @property
    def text(self) -> str:
        return self._text

    @property
    def length16(self) -> int:
        return len(self._ends16)

    def offset16(self, line: int, column: int) -> int:
        """Fragment UTF-16 offset of a 1-based fragment line and column (lines counted at LF, as Xtext counts)."""
        line = max(1, min(line, len(self._line_starts16)))
        offset = self._line_starts16[line - 1] + max(column, 1) - 1
        return min(offset, self.length16)

    def in_placeholder(self, offset16: int) -> bool:
        return any(a <= offset16 < b for a, b in self._holes16)

    def host_start16(self, offset16: int) -> int:
        """start(i) of section 5, as a host UTF-16 offset."""
        return self._starts16[max(0, min(offset16, self.length16))]

    def host_end16(self, offset16: int) -> int:
        """end(b) of section 5, as a host UTF-16 offset."""
        if offset16 <= 0:
            return self._starts16[0]
        return self._ends16[min(offset16, self.length16) - 1]

    def host_position(self, line: int, column: int) -> tuple[int, int]:
        """Host 1-based line and UTF-16 column of a fragment position."""
        return self.host.position16(self.host_start16(self.offset16(line, column)))

    def runs(self) -> list[list[int]]:
        """The canonical runs of section 5: [fragmentOffset, hostLine, hostColumn, length]."""
        result: list[list[int]] = []
        for i in range(self.length16):
            line, column = self.host.position16(self._starts16[i])
            if result:
                last = result[-1]
                if last[1] == line and last[2] + last[3] == column and last[0] + last[3] == i:
                    last[3] += 1
                    continue
            result.append([i, line, column, 1])
        return result

    def literal_positions(self) -> tuple[tuple[int, int], tuple[int, int]]:
        """Host positions of the literal's first and last character."""
        return self.host.position(self.literal_start), self.host.position(self.literal_end - 1)

    def interpolation_positions(self) -> list[tuple[int, int]]:
        return [self.host.position(offset) for offset in self.interpolations]

