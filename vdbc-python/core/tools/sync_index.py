#!/usr/bin/env python3
"""Keep the coverage index files the core ships identical to the toolchain's.

The core answers every construct question from `src/vecdsl/_index/<vendor>.json`, which must be the files of
`org.ftn.vecDSL/src/org/ftn/vecDSL/coverage/index/` byte for byte (the files the toolchain's runtime bundle carries).

  python vdbc-python/core/tools/sync_index.py           check: exit 1 when a file differs, is missing or is extra
  python vdbc-python/core/tools/sync_index.py --write   copy the toolchain's files into the package

Run from anywhere; paths are found from this file. Standard library only.
"""

from __future__ import annotations

import argparse
import hashlib
import shutil
import sys
from pathlib import Path

CORE = Path(__file__).resolve().parent.parent
ROOT = CORE.parent.parent
SOURCE = ROOT / "org.ftn.vecDSL" / "src" / "org" / "ftn" / "vecDSL" / "coverage" / "index"
SHIPPED = CORE / "src" / "vecdsl" / "_index"


def digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--write", action="store_true", help="copy the toolchain's index files into the package")
    args = parser.parse_args(argv)
    source = {p.name: p for p in sorted(SOURCE.glob("*.json"))}
    shipped = {p.name: p for p in sorted(SHIPPED.glob("*.json"))}
    if not source:
        print(f"no index files in {SOURCE}", file=sys.stderr)
        return 2
    if args.write:
        SHIPPED.mkdir(parents=True, exist_ok=True)
        for name, path in source.items():
            shutil.copyfile(path, SHIPPED / name)
        for name in sorted(set(shipped) - set(source)):
            print(f"{name}: shipped but not in the toolchain; remove it from the package", file=sys.stderr)
        print(f"copied {len(source)} index files")
        return 0
    problems = []
    for name in sorted(set(source) | set(shipped)):
        if name not in shipped:
            problems.append(f"{name}: missing from the package")
        elif name not in source:
            problems.append(f"{name}: shipped but not in the toolchain")
        elif digest(source[name]) != digest(shipped[name]):
            problems.append(f"{name}: differs from the toolchain's file")
    for problem in problems:
        print(problem)
    print(f"{len(source)} index files compared, {len(problems)} differences")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
