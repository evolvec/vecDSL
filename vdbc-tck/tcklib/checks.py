"""The check list: parsed from the TCK checks table of vdbc/TRACEABILITY.md, rendered as vdbc-tck/CHECKS.md."""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass, field

from tcklib.common import HOSTS

LEVELS = ("Core", "Execute", "Core and Execute", "none")
STATUSES = ("implemented", "pending", "not applicable")
_RANGE = re.compile(r"^(?P<prefix>[A-Z0-9-]+-)(?P<first>\d+) to (?P=prefix)(?P<last>\d+)$")
_ROW = re.compile(r"^\|(?P<cells>.*)\|\s*$")


@dataclass(frozen=True)
class Check:
    id: str
    level: str
    statement: str
    row: str
    status: dict[str, str] = field(default_factory=dict)

    def runs_at(self, level: str) -> bool:
        """Whether the runner dispatches the check at runner level `level` (core or execute)."""
        if self.level == "none":
            return False
        if level == "core":
            return self.level in ("Core", "Core and Execute")
        return True


def _cells(line: str) -> list[str] | None:
    match = _ROW.match(line.strip())
    if not match:
        return None
    return [c.strip() for c in re.split(r"(?<!\\)\|", match.group("cells"))]


def expand(row_id: str) -> list[str]:
    """The check ids of a table row: `T-BIND-1 to T-BIND-5` is five ids."""
    match = _RANGE.match(row_id)
    if not match:
        return [row_id]
    prefix = match.group("prefix")
    return [f"{prefix}{n}" for n in range(int(match.group("first")), int(match.group("last")) + 1)]


def parse_traceability(text: str) -> list[Check]:
    """The checks of the `## TCK checks` table, in table order, ranges expanded."""
    lines = text.splitlines()
    try:
        start = next(i for i, line in enumerate(lines) if line.strip() == "## TCK checks")
    except StopIteration as error:
        raise ValueError("vdbc/TRACEABILITY.md has no '## TCK checks' section") from error
    checks: list[Check] = []
    header_seen = False
    for line in lines[start + 1:]:
        if line.startswith("## "):
            break
        cells = _cells(line)
        if cells is None:
            if header_seen and checks:
                break
            continue
        if not header_seen:
            if cells[:3] != ["check", "asserts", "level"]:
                raise ValueError(f"unexpected TCK checks header: {line}")
            header_seen = True
            continue
        if set(cells[0]) <= {"-", ":", " "}:
            continue
        if len(cells) != 3:
            raise ValueError(f"TCK checks row with {len(cells)} cells: {line}")
        row_id, statement, level = cells
        if level not in LEVELS:
            raise ValueError(f"unknown level {level!r} in row {row_id}")
        for check_id in expand(row_id):
            checks.append(Check(check_id, level, statement, row_id))
    ids = [c.id for c in checks]
    duplicates = sorted({i for i in ids if ids.count(i) > 1})
    if duplicates:
        raise ValueError(f"duplicate check ids: {', '.join(duplicates)}")
    return checks


def with_status(checks: list[Check], table: dict[str, dict[str, list[str]]]) -> list[Check]:
    """Apply the per-host status table: `implemented` and `notApplicable`, each host -> ids; pending otherwise."""
    known = {c.id for c in checks}
    for kind in table.values():
        for host, ids in kind.items():
            if host not in HOSTS:
                raise ValueError(f"unknown host {host!r} in the status table")
            unknown = sorted(set(ids) - known)
            if unknown:
                raise ValueError(f"status table names unknown checks: {', '.join(unknown)}")
    result = []
    for check in checks:
        status = {}
        for host in HOSTS:
            if check.id in table.get("implemented", {}).get(host, []):
                status[host] = "implemented"
            elif check.id in table.get("notApplicable", {}).get(host, []):
                status[host] = "not applicable"
            else:
                status[host] = "pending"
        result.append(Check(check.id, check.level, check.statement, check.row, status))
    return result


@dataclass(frozen=True)
class SelfCheck:
    id: str
    statement: str
    how: str


SELF_CHECKS = (
    SelfCheck("K-1", "CHECKS.md is the rendering of the TCK checks table of vdbc/TRACEABILITY.md.",
              "`python vdbc-tck/tools/checks_from_traceability.py --check`"),
    SelfCheck("K-2", "Every file of expected/ is reproduced by the vecDSL toolchain (vecdsl-cli).",
              "`python vdbc-tck/run_tck.py --check-expected --jar <jar>`"),
    SelfCheck("K-3", "Every program of programs/ gets the `vecdsl check` result its expected.json records.",
              "`python vdbc-tck/run_tck.py --check-expected --jar <jar>`"),
    SelfCheck("K-4", "The runner and the adapter protocol work end to end: every check is dispatched and answered.",
              "`python vdbc-tck/run_tck.py --host dummy --adapter \"python vdbc-tck/tools/dummy_adapter.py\" "
              "--level core`"),
)


_PAREN = re.compile(r" ?\(([^()]*)\)")
_DECISION = re.compile(r"^D\d+$")


def without_decisions(statement: str) -> str:
    """The statement without decision-number citations: a parenthesis that holds only decision numbers is dropped,
    one that also cites a section keeps the section."""

    def keep(match: re.Match[str]) -> str:
        items = [item for item in match.group(1).split(", ") if not _DECISION.match(item.strip())]
        if not items:
            return ""
        lead = " " if match.group(0).startswith(" ") else ""
        return f"{lead}({', '.join(items)})"

    return _PAREN.sub(keep, statement)


def source_digest(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def render(checks: list[Check], source_sha256: str) -> str:
    rows = len({c.row for c in checks})
    lines = [
        "# VDBC TCK checks",
        "",
        "Generated from the TCK checks table of [vdbc/TRACEABILITY.md](../vdbc/TRACEABILITY.md) by",
        "`tools/checks_from_traceability.py`, with the per-host status of `tools/check_status.json`. Regenerate it with",
        "`python vdbc-tck/tools/checks_from_traceability.py`; `--check` reports a stale file.",
        "",
        f"Source SHA-256: `{source_sha256}`",
        "",
        f"{len(checks)} checks from {rows} rows of the table (a row `X-1 to X-n` is n checks). Levels: Core needs no",
        "vendor instance; Execute needs one; Conformant is Execute run in continuous integration; `none` is checked",
        "outside the runner. Status per host: implemented (the host adapter answers the check), pending, not applicable.",
        "",
        "| id | level | python | typescript | java | asserts |",
        "|---|---|---|---|---|---|",
    ]
    for check in checks:
        status = " | ".join(check.status.get(h, "pending") for h in HOSTS)
        lines.append(f"| {check.id} | {check.level} | {status} | {without_decisions(check.statement)} |")
    lines += [
        "",
        "## Kit self-checks",
        "",
        "Checks of the kit itself, host-neutral, implemented by the kit's own tools.",
        "",
        "| id | asserts | how | status |",
        "|---|---|---|---|",
    ]
    for self_check in SELF_CHECKS:
        lines.append(f"| {self_check.id} | {self_check.statement} | {self_check.how} | implemented |")
    return "\n".join(lines) + "\n"


def parse_checks_md(text: str) -> tuple[list[Check], list[str]]:
    """The checks and the self-check ids of a CHECKS.md."""
    checks: list[Check] = []
    self_ids: list[str] = []
    section = "checks"
    for line in text.splitlines():
        if line.startswith("## Kit self-checks"):
            section = "self"
            continue
        cells = _cells(line)
        if cells is None or cells[0] in ("id",) or set(cells[0]) <= {"-", ":", " "}:
            continue
        if section == "checks" and len(cells) == 6:
            status = dict(zip(HOSTS, cells[2:5]))
            checks.append(Check(cells[0], cells[1], cells[5], cells[0], status))
        elif section == "self":
            self_ids.append(cells[0])
    return checks, self_ids
