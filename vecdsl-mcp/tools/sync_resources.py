"""Checks (default) or writes (--write) the specification files and samples vecdsl-mcp ships as resources against
their sources in the repository, byte for byte. CI runs the check (ci/mcp.sh); after a change of the grammar, the IR
schema, SEMANTICS.md or a sample, run it with --write."""

from __future__ import annotations

import argparse
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DATA = Path(__file__).resolve().parents[1] / "src" / "vecdsl_mcp" / "data"
FILES = {
    "VecDSL-1.1.xtext": "spec/VecDSL-1.1.xtext",
    "GRAMMAR.md": "spec/GRAMMAR.md",
    "SEMANTICS.md": "spec/SEMANTICS.md",
    "vecdsl-ir-1.1.schema.json": "spec/ir/vecdsl-ir-1.1.schema.json",
}


def pairs() -> list[tuple[Path, Path]]:
    found = [(ROOT / source, DATA / name) for name, source in FILES.items()]
    for program in sorted((ROOT / "spec" / "conformance").glob("*/program.vecDSL")):
        name = program.parent.name
        if name.endswith(("_demo", "_full")):
            found.append((program, DATA / "samples" / f"{name}.vecDSL"))
    return found


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--write", action="store_true")
    args = parser.parse_args(argv)
    found = pairs()
    shipped = {p.name for p in (DATA / "samples").glob("*.vecDSL")}
    wanted = {target.name for source, target in found if target.parent.name == "samples"}
    differences = 0
    for source, target in found:
        if target.is_file() and target.read_bytes() == source.read_bytes():
            continue
        differences += 1
        if args.write:
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(source, target)
            print(f"written: {target.relative_to(DATA)}")
        else:
            print(f"differs: {target.relative_to(DATA)} (source {source.relative_to(ROOT)})")
    for extra in sorted(shipped - wanted):
        differences += 1
        print(f"no source: samples/{extra}" + (" (remove it)" if args.write else ""))
    print(f"{len(found)} resource files compared, {differences} differences")
    return 0 if args.write or differences == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
