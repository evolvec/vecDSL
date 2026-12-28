"""ARCH-PENDING-PHRASE: the refusal "has no <Vendor> mapping yet" belongs to pending rows only, and no row is pending in part.

A row is pending when the vendor's shipped coverage index marks it `"pending": "construct"` (the rule of
org.ftn.vecDSL/tools/coverage_index.py: its notes start with "generation pending" or say there is no mapping yet; the same
rows the coverage index counts). A refusal cannot be tied to its row by text, so the gate works per vendor: the phrase
may occur in the generator, runtime and driver sources of a vendor that still has at least one pending row, and nowhere
else. With 0 pending rows in 14 vendors it occurs in no generator, runtime or driver at all.

A row is pending in part ("pending": "part") when its notes say "generation pending" about one of its values. No shipped
row may be: a value is generated, unsupported, or "not generated in 2.0" with a way out in the notes. The words
"generation pending" may therefore occur in no scanned source either.

Scanned: the generator sources and runtime templates of every vendor (org.ftn.vecDSL/src/.../generator/<vendor>/, the
Xtend output org.ftn.vecDSL/xtend-gen/.../generator/<vendor>/) and the runtime copies the drivers ship (vdbc-python,
vdbc-typescript and vdbc-java drivers/<vendor>). Documentation (*.md) is not scanned: COVERAGE.md notes use "no mapping
yet" to mark pending rows on purpose.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from pathlib import Path

PHRASE = re.compile(r"has no (?:[\w.-]+ )?mapping yet")
PART = re.compile(r"generation[ -]pending")
SUFFIXES = (".xtend", ".java", ".py", ".ts", ".template", ".mjs")
SKIP_PARTS = {"node_modules", "dist", "build", "target", "bin", "__pycache__", ".venv"}
INDEX = Path("org.ftn.vecDSL/src/org/ftn/vecDSL/coverage/index")


@dataclass(frozen=True)
class Occurrence:
    vendor: str
    file: str
    line: int
    text: str


def pending_vendors(repo: Path) -> dict[str, int]:
    """Vendor id to the number of its pending rows ("pending": "construct") in the shipped coverage index."""
    result: dict[str, int] = {}
    for path in sorted((repo / INDEX).glob("*.json")):
        index = json.loads(path.read_text(encoding="utf-8"))
        result[index.get("vendor", path.stem)] = sum(1 for row in index.get("constructs", []) if row.get("pending") == "construct")
    return result


def part_rows(repo: Path) -> list[tuple[str, str]]:
    """(vendor, construct) of every shipped row that is pending in part ("pending": "part")."""
    result = []
    for path in sorted((repo / INDEX).glob("*.json")):
        index = json.loads(path.read_text(encoding="utf-8"))
        result += [(index.get("vendor", path.stem), row["construct"]) for row in index.get("constructs", [])
                   if row.get("pending") == "part"]
    return result


def _roots(repo: Path, vendor: str) -> list[Path]:
    return [repo / "org.ftn.vecDSL/src/org/ftn/vecDSL/generator" / vendor,
            repo / "org.ftn.vecDSL/xtend-gen/org/ftn/vecDSL/generator" / vendor,
            repo / "vdbc-python/drivers" / vendor,
            repo / "vdbc-typescript/drivers" / vendor,
            repo / "vdbc-java/drivers" / vendor]


def scan(repo: Path, vendors: list[str], phrase: re.Pattern[str] = PHRASE) -> list[Occurrence]:
    """Every line of a scanned source of the given vendors that holds the phrase."""
    found: list[Occurrence] = []
    for vendor in vendors:
        for root in _roots(repo, vendor):
            if not root.is_dir():
                continue
            for path in sorted(root.rglob("*")):
                if not path.is_file() or path.suffix not in SUFFIXES or SKIP_PARTS & set(path.relative_to(root).parts):
                    continue
                for number, line in enumerate(path.read_text(encoding="utf-8", errors="replace").splitlines(), 1):
                    if phrase.search(line):
                        found.append(Occurrence(vendor, path.relative_to(repo).as_posix(), number, line.strip()[:160]))
    return found


def check(repo: Path) -> tuple[dict[str, int], list[Occurrence], list[Occurrence]]:
    """The pending rows per vendor, the occurrences allowed (in a vendor with pending rows) and the violations."""
    pending = pending_vendors(repo)
    occurrences = scan(repo, sorted(pending))
    allowed = [o for o in occurrences if pending.get(o.vendor, 0) > 0]
    violations = [o for o in occurrences if pending.get(o.vendor, 0) == 0]
    return pending, allowed, violations


def check_parts(repo: Path) -> tuple[list[tuple[str, str]], list[Occurrence]]:
    """The shipped rows that are pending in part, and the sources that say "generation pending"; both are violations."""
    return part_rows(repo), scan(repo, sorted(pending_vendors(repo)), PART)
