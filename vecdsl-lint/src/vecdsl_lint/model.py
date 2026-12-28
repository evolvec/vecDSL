"""Findings and extraction results."""

from __future__ import annotations

from dataclasses import dataclass, field

from .fragment import Fragment

SEVERITIES = ("information", "warning", "error")

LINT_MESSAGES = {
    "VL000": "the file cannot be read or tokenized, so its vecDSL fragments are not checked",
    "VL001": "use a $parameter instead of interpolation",
    "VL002": "the language=vecdsl marker applies to no text literal",
    "VL003": "the program is assembled at run time; write it as one literal and bind values with $parameters",
}


@dataclass
class Finding:
    """One diagnostic in a host file (1-based lines, 1-based UTF-16 columns)."""

    code: str
    severity: str
    message: str
    line: int
    column: int
    end_line: int
    end_column: int
    source: str = "vecdsl-lint"
    detail: str | None = None
    fragment: int | None = None  # index of the fragment in its file

    def key(self) -> tuple[int, int, str, str]:
        return self.line, self.column, self.code, self.message


@dataclass
class Extraction:
    """The fragments of one host file and the findings of the extraction (VL codes)."""

    host: str
    fragments: list[Fragment] = field(default_factory=list)
    findings: list[Finding] = field(default_factory=list)


def lint_finding(code: str, position: tuple[int, int], end: tuple[int, int] | None = None,
                 message: str | None = None) -> Finding:
    end = end or position
    return Finding(code, "warning", message or LINT_MESSAGES[code], position[0], position[1], end[0], end[1])
