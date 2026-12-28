"""Text, JSON and SARIF 2.1.0 reports."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from . import __version__
from .check import FileResult
from .model import LINT_MESSAGES

SARIF_SCHEMA = "https://raw.githubusercontent.com/oasis-tcs/sarif-spec/main/sarif-2.1/schema/sarif-schema-2.1.0.json"
_LEVEL = {"error": "error", "warning": "warning", "information": "note"}
_RULES = dict(LINT_MESSAGES)
_RULES.update({
    "VC001": "construct unsupported on the target (coverage row unsupported)",
    "VC002": "construct supported by the vendor, generation pending",
    "VC003": "value unsupported on the target (generator refusal)",
    "VC004": "the program's targets list excludes the target",
})


def counts(results: list[FileResult]) -> dict[str, int]:
    total = {"files": len(results), "fragments": 0, "errors": 0, "warnings": 0, "information": 0, "suppressed": 0}
    for result in results:
        total["fragments"] += len(result.fragments)
        total["suppressed"] += sum(1 for fragment in result.fragments if fragment.suppressed)
        for finding in result.findings:
            key = {"error": "errors", "warning": "warnings"}.get(finding.severity, "information")
            total[key] += 1
    return total


def text(results: list[FileResult]) -> str:
    lines = []
    for result in results:
        for f in result.findings:
            lines.append(f"{result.display}:{f.line}:{f.column}: {f.severity} {f.code} {f.message}")
    c = counts(results)
    summary = f"{c['files']} files, {c['fragments']} fragments, {c['errors']} errors, {c['warnings']} warnings"
    if c["suppressed"]:
        summary += f", {c['suppressed']} suppressed"
    lines.append(summary)
    return "\n".join(lines) + "\n"


def as_json(results: list[FileResult], target: str | None) -> dict[str, Any]:
    files = []
    for result in results:
        fragments = []
        for fragment in result.fragments:
            start, end = fragment.literal_positions()
            fragments.append({"form": fragment.form.value, "start": list(start), "end": list(end),
                              "checked": fragment.checked, "suppressed": fragment.suppressed})
        findings = []
        for f in result.findings:
            entry: dict[str, Any] = {"severity": f.severity, "code": f.code, "message": f.message, "line": f.line,
                                     "column": f.column, "source": f.source}
            if f.detail is not None:
                entry["detail"] = f.detail
            if f.fragment is not None:
                entry["fragment"] = f.fragment
            findings.append(entry)
        files.append({"path": result.display, "host": result.host, "fragments": fragments, "findings": findings})
    return {"vecdsl-lint": __version__, "embedding": 2, "target": target, "files": files, "summary": counts(results)}


def sarif(results: list[FileResult], root: Path) -> dict[str, Any]:
    used: list[str] = []
    entries = []
    for result in results:
        for f in result.findings:
            if f.code not in used:
                used.append(f.code)
            properties: dict[str, Any] = {"source": f.source}
            if f.detail is not None:
                properties["detail"] = f.detail
            entries.append({
                "ruleId": f.code,
                "ruleIndex": used.index(f.code),
                "level": _LEVEL.get(f.severity, "warning"),
                "message": {"text": f.message},
                "locations": [{"physicalLocation": {
                    "artifactLocation": {"uri": result.display, "uriBaseId": "SRCROOT"},
                    "region": {"startLine": f.line, "startColumn": f.column, "endLine": f.end_line,
                               "endColumn": max(f.end_column, f.column)},
                }}],
                "properties": properties,
            })
    rules = [{"id": code, "shortDescription": {"text": _RULES.get(code, f"vecDSL toolchain diagnostic {code}")}}
             for code in used]
    return {
        "$schema": SARIF_SCHEMA,
        "version": "2.1.0",
        "runs": [{
            "tool": {"driver": {"name": "vecdsl-lint", "version": __version__,
                                "informationUri": "https://github.com/EvolVEC/vecDSL", "rules": rules}},
            "originalUriBaseIds": {"SRCROOT": {"uri": root.resolve().as_uri() + "/"}},
            "columnKind": "utf16CodeUnits",
            "results": entries,
        }],
    }
