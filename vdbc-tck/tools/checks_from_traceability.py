#!/usr/bin/env python3
"""Write vdbc-tck/CHECKS.md from the TCK checks table of vdbc/TRACEABILITY.md and tools/check_status.json.

Usage:
  python vdbc-tck/tools/checks_from_traceability.py           write CHECKS.md
  python vdbc-tck/tools/checks_from_traceability.py --check   exit 1 when CHECKS.md is not up to date
"""

from __future__ import annotations

import argparse
import difflib
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from tcklib.checks import parse_traceability, render, source_digest, with_status  # noqa: E402
from tcklib.common import CHECKS_MD, KIT, ROOT, TRACEABILITY, load_json, read_text  # noqa: E402


def table_section(text: str) -> str:
    """The `## TCK checks` section of TRACEABILITY.md, up to the next level-2 heading."""
    lines = text.splitlines()
    start = next(i for i, line in enumerate(lines) if line.strip() == "## TCK checks")
    end = next((i for i in range(start + 1, len(lines)) if lines[i].startswith("## ")), len(lines))
    return "\n".join(lines[start:end]).rstrip() + "\n"


def generate(root: Path = ROOT) -> str:
    text = read_text(root / TRACEABILITY).replace("\r\n", "\n")
    checks = with_status(parse_traceability(text), load_json(KIT / "tools" / "check_status.json"))
    return render(checks, source_digest(table_section(text)))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--check", action="store_true", help="report a stale CHECKS.md instead of writing it")
    args = parser.parse_args(argv)
    wanted = generate()
    target = ROOT / CHECKS_MD
    if args.check:
        current = read_text(target).replace("\r\n", "\n") if target.is_file() else ""
        if current == wanted:
            print(f"{CHECKS_MD}: up to date with {TRACEABILITY}")
            return 0
        print(f"{CHECKS_MD}: not up to date with {TRACEABILITY}; run tools/checks_from_traceability.py")
        diff = difflib.unified_diff(current.splitlines(), wanted.splitlines(), CHECKS_MD, "generated", lineterm="", n=0)
        for line in list(diff)[:40]:
            print(line)
        return 1
    with target.open("w", encoding="utf-8", newline="\n") as handle:
        handle.write(wanted)
    print(f"wrote {CHECKS_MD}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
