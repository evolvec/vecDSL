#!/usr/bin/env python3
"""The count audit: the numbers of ci/expected.env that follow from the sample folders, computed and compared.

Every count of ci/expected.env that is a function of the repository's folders is derived here from the folders and
compared with the file. A difference is a failure: either a sample came without its delta, or a delta was written
without its sample. The audit never writes: a baseline written from a measurement cannot detect a lost test.

Derived from the folders:
  - SAMPLES, CHECK_SUMMARY, IR_CHECK_SUMMARY: the programs org.ftn.vecDSL.tests/samples/*.vecDSL (ci/samples.sh);
  - GEN_OWN_FILES: the sum over those samples of GEN_FILES_PER_SAMPLE of the sample's vendor;
  - VENDORS: one per coverage index of the Python core (vdbc-python/core/src/vecdsl/_index/*.json);
  - JAVA_EQUALITY cases: targets x (programs + programs with ir.json) of spec/conformance (vdbc-java/tools/equality.py),
    so +28 per new sample with 14 targets;
  - PY_TCK_CORE, TS_CORE_TCK, JAVA_TCK_CORE: the checks and cases vdbc-tck/run_tck.py builds at level Core, counted
    with the runner's own load_checks and build (+74 per host per new sample);
  - TS_DRIVER_<V>_TCK, JAVA_DRIVER_<V>_TCK: the checks and cases the runner builds at level Execute for target V (+9 per
    vendor and +11 on the sample's own target for a new sample: the 2 more are the cases of its results.json, which
    exist once it has been recorded);
  - RefusalRecordsTest: one case per conformance sample with ir.json and one more when it has a targets line (2 per
    targeted sample), plus the class's 2 @Test methods; compared with a surefire report when --surefire names
    one (the tests job), otherwise printed as derived.
Reported, not compared: the Pinecone TCK lines of TypeScript and Java, which are measured by hand against a Starter
project on a chosen set of checks (ci/README.md), so they are not a function of the folders alone.

Usage (repository root):
  python ci/count_audit.py [--root DIR] [--env FILE] [--surefire DIR] [--json FILE]
Exit status 0 when every compared count is equal, 1 otherwise, 2 on a usage error. Standard library only.
"""
from __future__ import annotations

import argparse
import importlib.util
import json
import re
import sys
import xml.etree.ElementTree as ElementTree
from pathlib import Path
from types import ModuleType

TCK_LINE = re.compile(r"(\d+) checks, (\d+) cases")
TARGETS_LINE = re.compile(r"(?m)^targets \[[^\]]*\]\r?\n")
NOT_FROM_FOLDERS = {"pinecone": "measured by hand on a Starter project on a chosen set of checks"}
REFUSAL_TEST_METHODS = 2  # the two @Test methods of RefusalRecordsTest besides its dynamic tests


def read_env(path: Path) -> dict[str, str]:
    values: dict[str, str] = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        match = re.match(r'^([A-Z][A-Z0-9_]*)=(?:"([^"]*)"|(\S*))', line.rstrip("\r"))
        if match:
            values[match.group(1)] = match.group(2) if match.group(2) is not None else match.group(3)
    return values


def first_number(text: str) -> str:
    match = re.match(r"(\d+)", text)
    return match.group(1) if match else text or "?"


def tck_pair(text: str) -> str:
    match = TCK_LINE.search(text)
    return f"{match.group(1)} checks, {match.group(2)} cases" if match else (text or "?")


def load_runner(root: Path) -> ModuleType | None:
    """vdbc-tck/run_tck.py as a module (its load_checks and build), or None when the tree has no TCK."""
    path = root / "vdbc-tck" / "run_tck.py"
    if not path.is_file():
        return None
    sys.path.insert(0, str(path.parent))
    name = "count_audit_run_tck"
    spec = importlib.util.spec_from_file_location(name, path)
    if spec is None or spec.loader is None:
        return None
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


def tck_count(runner: ModuleType, level: str, targets: list[str] | None) -> str:
    checks = [check for check in runner.load_checks() if check.runs_at(level)]
    cases = sum(len(runner.build(check.id, targets)) for check in checks)
    return f"{len(checks)} checks, {cases} cases"


def conformance(root: Path) -> list[Path]:
    folder = root / "spec" / "conformance"
    if not folder.is_dir():
        return []
    return [p for p in sorted(folder.iterdir()) if (p / "program.vecDSL").is_file()]


def refusal_records(root: Path) -> int:
    """RefusalRecordsTest's runs: every sample with ir.json as written, once more without its targets line when it has
    one (org.ftn.vecDSL.tests/.../RefusalRecordsTest.java, programs()), and the class's @Test methods."""
    runs = REFUSAL_TEST_METHODS
    for sample in conformance(root):
        if not (sample / "ir.json").is_file():
            continue
        text = (sample / "program.vecDSL").read_text(encoding="utf-8")
        runs += 2 if TARGETS_LINE.search(text) else 1
    return runs


def surefire_runs(folder: Path, name: str) -> int | None:
    runs = None
    for report in sorted(folder.glob("TEST-*.xml")):
        suite = ElementTree.parse(report).getroot()
        if (suite.get("name") or "").rsplit(".", 1)[-1] == name:
            runs = (runs or 0) + int(suite.get("tests") or 0)
    return runs


def audit(root: Path, env: Path, surefire: Path | None = None) -> list[tuple[str, str, str, str]]:
    """Rows (status, name, ci/expected.env, from the folders); status is ok, FAIL or info (reported, not compared)."""
    values = read_env(env)
    rows: list[tuple[str, str, str, str]] = []

    def row(name: str, have: str, want: str) -> None:
        rows.append(("ok" if have == want else "FAIL", name, have, want))

    samples = sorted((root / "org.ftn.vecDSL.tests" / "samples").glob("*.vecDSL"))
    n = len(samples)
    row("SAMPLES", values.get("SAMPLES", "?"), str(n))
    row("CHECK_SUMMARY programs", first_number(values.get("CHECK_SUMMARY", "")), str(n))
    ir = re.match(r"(\d+) programs, (\d+) round trips", values.get("IR_CHECK_SUMMARY", ""))
    row("IR_CHECK_SUMMARY programs", ir.group(1) if ir else "?", str(n))
    row("IR_CHECK_SUMMARY round trips", ir.group(2) if ir else "?", str(n))
    per_vendor = dict(pair.split("=", 1) for pair in values.get("GEN_FILES_PER_SAMPLE", "").split() if "=" in pair)
    unknown = [s.stem for s in samples if s.stem.rsplit("_", 1)[0] not in per_vendor]
    own = sum(int(per_vendor[s.stem.rsplit("_", 1)[0]]) for s in samples if s.stem.rsplit("_", 1)[0] in per_vendor)
    row("GEN_OWN_FILES", values.get("GEN_OWN_FILES", "?"), str(own) if not unknown else f"? (no count for {unknown})")
    index = sorted((root / "vdbc-python" / "core" / "src" / "vecdsl" / "_index").glob("*.json"))
    row("VENDORS", str(len(values.get("VENDORS", "").split())), str(len(index)))
    programs = conformance(root)
    with_ir = [p for p in programs if (p / "ir.json").is_file()]
    row("JAVA_EQUALITY cases", first_number(values.get("JAVA_EQUALITY", "")), str(len(index) * (len(programs) + len(with_ir))))

    runner = load_runner(root)
    if runner is not None:
        core = tck_count(runner, "core", None)
        for key in ("PY_TCK_CORE", "TS_CORE_TCK", "JAVA_TCK_CORE"):
            if key in values:
                row(key, tck_pair(values[key]), core)
        for vendor in values.get("VENDORS", "").split():
            keys = [k for k in (f"TS_DRIVER_{vendor.upper()}_TCK", f"JAVA_DRIVER_{vendor.upper()}_TCK") if k in values]
            if not keys:
                continue
            derived = tck_count(runner, "execute", [vendor])
            for key in keys:
                if vendor in NOT_FROM_FOLDERS:
                    rows.append(("info", key, tck_pair(values[key]), f"{derived} with every check; {NOT_FROM_FOLDERS[vendor]}"))
                else:
                    row(key, tck_pair(values[key]), derived)

    derived_refusals = str(refusal_records(root))
    measured = surefire_runs(surefire, "RefusalRecordsTest") if surefire and surefire.is_dir() else None
    if measured is None:
        rows.append(("info", "RefusalRecordsTest runs", "no surefire report", derived_refusals))
    else:
        row("RefusalRecordsTest runs (surefire)", str(measured), derived_refusals)
    return rows


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--root", type=Path, default=Path(__file__).resolve().parent.parent)
    parser.add_argument("--env", type=Path, help="default: ROOT/ci/expected.env")
    parser.add_argument("--surefire", type=Path, help="a surefire report folder of the tests job")
    parser.add_argument("--json", type=Path, help="also write the rows as JSON")
    args = parser.parse_args(argv)
    env = args.env or args.root / "ci" / "expected.env"
    if not env.is_file():
        print(f"count audit: {env} is missing")
        return 2
    rows = audit(args.root, env, args.surefire)
    for status, name, have, want in rows:
        print(f"{status:<4} {name}: ci/expected.env {have}, from the folders {want}")
    compared = [r for r in rows if r[0] != "info"]
    different = [r for r in compared if r[0] == "FAIL"]
    if args.json:
        with open(args.json, "w", encoding="utf-8", newline="\n") as out:
            json.dump([dict(zip(("status", "name", "expected_env", "folders"), r)) for r in rows], out, indent=1)
    print(f"count audit: {len(compared)} counts, {len(different)} different")
    return 1 if different else 0


if __name__ == "__main__":
    sys.exit(main())
