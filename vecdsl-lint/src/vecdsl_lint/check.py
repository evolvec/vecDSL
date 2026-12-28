"""Checks the fragments of host files with the toolchain and maps the diagnostics back (EMBEDDING.md, 5 and 6)."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Protocol

from .extract import extract, host_of
from .fragment import Fragment
from .model import Finding
from .positions import utf16_len

COVERAGE = "vecdsl.coverage.unsupported"
GENERATOR_HOST = {"python": "python", "typescript": "typescript", "javascript": "typescript", "java": "java"}


class Prepares(Protocol):
    def targets(self) -> list[str]: ...

    def prepare(self, text: str, target: str, host: str | None) -> dict[str, Any]: ...


@dataclass
class FileResult:
    path: Path
    display: str
    host: str
    fragments: list[Fragment] = field(default_factory=list)
    findings: list[Finding] = field(default_factory=list)


def read_host_file(path: Path) -> str:
    """The text of a host file as an editor shows it: UTF-8, a byte order mark dropped."""
    return path.read_bytes().decode("utf-8-sig")


def _statement_position(fragment: Fragment, line: int) -> tuple[int, int]:
    lines = fragment.text.split("\n")
    text = lines[line - 1] if 0 < line <= len(lines) else ""
    return fragment.host_position(line, utf16_len(text[:len(text) - len(text.lstrip())]) + 1)


def _targets_position(fragment: Fragment) -> tuple[int, int]:
    match = re.search(r"(?<![\w-])targets(?![\w-])", fragment.text)
    if match is None:
        return fragment.host_position(1, 1)
    before = fragment.text[:match.start()]
    line = before.count("\n") + 1
    return fragment.host_position(line, utf16_len(before[before.rfind("\n") + 1:]) + 1)


def check_fragment(fragment: Fragment, index: int, host: str, toolchain: Prepares, target: str | None,
                   default_target: str) -> list[Finding]:
    """The toolchain's findings for one fragment, in host positions."""
    findings: list[Finding] = []
    response = toolchain.prepare(fragment.text, target or default_target,
                                 GENERATOR_HOST[host] if target is not None else None)

    def add(code: str, severity: str, message: str, position: tuple[int, int], detail: str | None) -> None:
        findings.append(Finding(code, severity, message, position[0], position[1], position[0], position[1],
                                "toolchain", detail, index))

    for diagnostic in response.get("diagnostics", []):
        code = str(diagnostic.get("code"))
        if code == COVERAGE and target is None:
            continue
        offset = fragment.offset16(int(diagnostic.get("line", 1)), int(diagnostic.get("column", 1)))
        if fragment.in_placeholder(offset):
            continue
        position = fragment.host.position16(fragment.host_start16(offset))
        if code == COVERAGE:
            add("VC001", "warning", str(diagnostic.get("message")), position, code)
        else:
            add(code, str(diagnostic.get("severity", "error")), str(diagnostic.get("message")), position, None)
    if target is None:
        return findings
    if response.get("admitted") is False:
        add("VC004", "error", f"the program's targets list excludes the target {target}", _targets_position(fragment),
            "VC004")
    statements = response.get("statements") or []
    for statement in statements:
        for construct in statement.get("constructs", []):
            for vendor in construct.get("vendors", []):
                if vendor.get("vendor") == target and vendor.get("generationPending"):
                    add("VC002", "warning", f"{construct.get('construct')}: generation for {target} is pending",
                        _statement_position(fragment, int(statement.get("line", 1))), str(construct.get("construct")))
    for refusal in response.get("refusals") or []:
        index_of = refusal.get("index")
        line = int(statements[index_of].get("line", 1)) if isinstance(index_of, int) and index_of < len(
            statements) else 1
        add("VC003", "warning", str(refusal.get("message")), _statement_position(fragment, line),
            str(refusal.get("feature")))
    return findings


def check_file(path: Path, display: str, toolchain: Prepares | None, target: str | None) -> FileResult:
    """Extracts the fragments of a host file and, with a toolchain, checks each one."""
    host = host_of(path)
    assert host is not None
    result = FileResult(path, display, host)
    try:
        text = read_host_file(path)
    except (OSError, UnicodeDecodeError) as error:
        result.findings.append(Finding("VL000", "warning", f"cannot read the file as UTF-8: {error}", 1, 1, 1, 1))
        return result
    extraction = extract(text, path)
    result.fragments = extraction.fragments
    result.findings.extend(extraction.findings)
    if toolchain is not None:
        default_target = toolchain.targets()[0] if target is None else target
        for index, fragment in enumerate(extraction.fragments):
            if fragment.checked and not fragment.suppressed:
                result.findings.extend(check_fragment(fragment, index, host, toolchain, target, default_target))
    result.findings.sort(key=lambda f: f.key())
    return result
