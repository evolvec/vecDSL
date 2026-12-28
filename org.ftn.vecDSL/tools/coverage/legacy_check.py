"""The command line of the vendor coverage scripts of
org.ftn.vecDSL/tools/. Each of those scripts writes its vendor's COVERAGE.md from tables of its own;
this module keeps their old form and adds the check that ci/coverage-index.sh runs.

  python org.ftn.vecDSL/tools/<vendor>_coverage.py ECORE TARGET        the old form: write TARGET (unchanged)
  python org.ftn.vecDSL/tools/<vendor>_coverage.py --check [--workspace DIR]
        write the table into a temporary folder and compare it with the vendor's COVERAGE.md, line ends ignored; nothing
        in the repository is written; exit 1 and the differing lines when the file is not what the script writes
  python org.ftn.vecDSL/tools/<vendor>_coverage.py --workspace DIR     write the vendor's COVERAGE.md of DIR

A script whose tables are older than its COVERAGE.md fails the check: that is a stale script or a row edited by hand,
and the owner of the vendor decides which one is right (the gate never edits a row).
"""
from __future__ import annotations

import contextlib
import difflib
import io
import tempfile
from pathlib import Path
from typing import Callable

ECORE = Path("org.ftn.vecDSL/model/generated/VecDSL.ecore")
SHOWN = 40


def coverage_md(workspace: Path, vendor: str) -> Path:
    return workspace / "org.ftn.vecDSL" / "src" / "org" / "ftn" / "vecDSL" / "generator" / vendor / "COVERAGE.md"


def run(main: Callable[[str, str], object], script: str, argv: list[str]) -> int:
    name = Path(script).name
    vendor = name[: -len("_coverage.py")] if name.endswith("_coverage.py") else name
    if argv and not argv[0].startswith("--"):
        if len(argv) != 2:
            print(f"usage: {name} ECORE TARGET | --check [--workspace DIR] | --workspace DIR")
            return 2
        main(argv[0], argv[1])
        return 0
    check = "--check" in argv
    rest = [a for a in argv if a != "--check"]
    workspace = Path(script).resolve().parents[2]
    if rest[:1] == ["--workspace"] and len(rest) == 2:
        workspace = Path(rest[1]).resolve()
    elif rest:
        print(f"usage: {name} ECORE TARGET | --check [--workspace DIR] | --workspace DIR")
        return 2
    ecore = workspace / ECORE
    target = coverage_md(workspace, vendor)
    if not check:
        main(str(ecore), str(target))
        return 0
    with tempfile.TemporaryDirectory() as scratch:
        written = Path(scratch) / "COVERAGE.md"
        with contextlib.redirect_stdout(io.StringIO()):
            main(str(ecore), str(written))
        want = written.read_bytes().decode("utf-8").replace("\r\n", "\n").splitlines()
    have = target.read_bytes().decode("utf-8").replace("\r\n", "\n").splitlines()
    relative = target.relative_to(workspace).as_posix()
    if have == want:
        print(f"{name} --check: {relative} up to date ({sum(1 for line in have if line.startswith('| '))} table lines)")
        return 0
    diff = [line for line in difflib.unified_diff(have, want, relative, f"{name} would write", lineterm="", n=0)]
    removed = sum(1 for line in diff if line.startswith("-") and not line.startswith("---"))
    print(f"{name} --check: {relative} is not what the script writes: {removed} lines differ "
          f"(a stale script or a row edited by hand; the gate never edits a row)")
    for line in diff[:SHOWN]:
        print("   " + line[:300])
    if len(diff) > SHOWN:
        print(f"   ... {len(diff) - SHOWN} more diff lines")
    return 1
