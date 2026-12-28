#!/usr/bin/env python3
"""The synthetic coverage index fixture of VC002: since the last pending rows closed, no shipped
coverage row is "generation pending", so VC002 is tested with an index that says so on purpose, never by keeping a row
pending.

The fixture is the shipped Qdrant index (org.ftn.vecDSL/.../coverage/index/qdrant.json) with one row, Snapshot.scope,
marked pending as a construct; T-PREP-4's program uses it (a shard snapshot). The folder it writes is the value of the
variable VECDSL_COVERAGE_INDEX_OVERLAY, which the toolchain (CoverageIndex.resource) and the three VDBC cores read: an
index file there replaces the shipped one of its vendor, so the core and the toolchain still read the same bytes and
the SHA-256 proof of `initialize` holds. run_tck.py starts the adapter of the checks in FIXTURE_CHECKS (T-PREP-4 and
T-ERR-2) with that variable; the core tests do the same in a child process.

Usage: pending_fixture.py [--out DIR]   (default vdbc-tck/work/fixtures/pending; prints the folder)
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
INDEX = ROOT / "org.ftn.vecDSL" / "src" / "org" / "ftn" / "vecDSL" / "coverage" / "index"
VENDOR = "qdrant"
CONSTRUCT = "Snapshot.scope"
NOTE = "generation pending (a synthetic coverage index fixture of the TCK, vdbc-tck/tools/pending_fixture.py; the shipped row is not pending)"
OVERLAY_ENV = "VECDSL_COVERAGE_INDEX_OVERLAY"
FIXTURE_CHECKS = ("T-PREP-4", "T-ERR-2")


def write(out: Path | None = None) -> Path:
    """Writes the fixture folder and returns it; the shipped row must exist and be native or concealed."""
    folder = out or ROOT / "vdbc-tck" / "work" / "fixtures" / "pending"
    document = json.loads((INDEX / f"{VENDOR}.json").read_text(encoding="utf-8"))
    rows = [row for row in document["constructs"] if row["construct"] == CONSTRUCT]
    if len(rows) != 1 or rows[0]["status"] not in ("native", "concealed"):
        raise SystemExit(f"{VENDOR}.json has no native or concealed row {CONSTRUCT}: the fixture needs another row")
    rows[0]["pending"] = "construct"
    rows[0]["notes"] = NOTE
    folder.mkdir(parents=True, exist_ok=True)
    (folder / f"{VENDOR}.json").write_text(json.dumps(document, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")
    return folder


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--out", type=Path, default=None)
    print(write(parser.parse_args().out))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
