#!/usr/bin/env python3
"""Record vdbc-tck/expected/ from the vecDSL toolchain (vecdsl-cli).

For every program of spec/conformance it writes `<program>/program.json` (pointers to the program, its IR and its
diagnostics document, its targets list, its IR hash); for every sample and every target `<sample>/<target>/check.json`
(`vecdsl check` of the sample with `targets [ t ]`) and `<sample>/<target>/explain.json` (the projection of
`vecdsl explain --target t --json`); and `coverage/<target>.json` (`vecdsl coverage --target t --json`),
`coverage/summary.json` (`vecdsl coverage --json`) and `coverage/index.json` (identity of each index file).

Usage:
  python vdbc-tck/tools/record_expected.py --jar vecdsl-cli/target/vecdsl-cli.jar [--out DIR]
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import tempfile
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from tcklib.common import (  # noqa: E402
    INDEX_DIR,
    KIT,
    ROOT,
    Program,
    corpus,
    ir_hash,
    load_json,
    read_text,
    rel,
    run,
    targets_of,
    vecdsl_command,
    vendors,
    with_targets,
    write_json,
)

_ISSUE = re.compile(r"^(?P<file>.*?):(?P<line>\d+):(?P<column>\d+): (?P<severity>error|warning|info) (?P<code>\S+) (?P<message>.*)$")


def program_json(program: Program, root: Path) -> dict[str, Any]:
    text = read_text(program.program)
    ir = program.ir
    return {
        "name": program.name,
        "kind": "sample" if program.valid else "rejected",
        "program": rel(program.program, root),
        "ir": rel(ir, root) if ir is not None else None,
        "diagnostics": rel(program.diagnostics, root),
        "targets": targets_of(text),
        "irHash": ir_hash(read_text(ir)) if ir is not None else None,
    }


def parse_issues(stdout: str) -> dict[str, list[dict[str, Any]]]:
    """The issues of a `vecdsl check` text run, by program file stem."""
    issues: dict[str, list[dict[str, Any]]] = {}
    for line in stdout.splitlines():
        match = _ISSUE.match(line.rstrip("\r"))
        if not match:
            continue
        stem = Path(match.group("file").replace("\\", "/")).stem
        issues.setdefault(stem, []).append(
            {
                "severity": match.group("severity"),
                "code": match.group("code"),
                "message": match.group("message"),
                "line": int(match.group("line")),
                "column": int(match.group("column")),
            }
        )
    return issues


def record_check(command: list[str], samples: list[Program], targets: list[str], out: Path, log: list[str]) -> None:
    for target in targets:
        with tempfile.TemporaryDirectory(prefix="vdbc-tck-") as tmp:
            programs = Path(tmp) / "programs"
            json_out = Path(tmp) / "json"
            programs.mkdir()
            json_out.mkdir()
            writable = True  # duckdb is a vendor id since specification 1.1
            for sample in samples:
                text = with_targets(read_text(sample.program), target if writable else None)
                with (programs / f"{sample.name}.vecDSL").open("w", encoding="utf-8", newline="") as handle:
                    handle.write(text)
            json_run = run(command, "check", "--json", "-o", str(json_out), str(programs))
            text_run = run(command, "check", str(programs))
            log.append(f"check {target}: json exit {json_run.status}, text exit {text_run.status}: "
                       f"{text_run.stdout.strip().splitlines()[-1] if text_run.stdout.strip() else text_run.stderr.strip()}")
            if json_run.status > 1 or text_run.status > 1:
                raise SystemExit(f"vecdsl check failed for target {target}: {json_run.stderr}{text_run.stderr}")
            issues = parse_issues(text_run.stdout)
            for sample in samples:
                errors = load_json(json_out / f"{sample.name}.json")["diagnostics"]
                warnings = [i for i in issues.get(sample.name, []) if i["severity"] != "error"]
                write_json(
                    out / sample.name / target / "check.json",
                    {
                        "sample": sample.name,
                        "target": target,
                        "targetsClause": f"targets [ {target} ]" if writable else None,
                        "status": 1 if errors else 0,
                        "errors": errors,
                        "warnings": warnings,
                    },
                )


def project_explain(document: dict[str, Any], sample: str, target: str) -> dict[str, Any]:
    statements = []
    for statement in document["statements"]:
        constructs = []
        for construct in statement["constructs"]:
            for vendor in construct["vendors"]:
                if vendor["vendor"] != target:
                    continue
                entry: list[Any] = [construct["construct"], vendor["status"]]
                if vendor["generationPending"] or vendor["row"] != construct["construct"]:
                    entry.append("pending" if vendor["generationPending"] else "")
                if vendor["row"] != construct["construct"]:
                    entry.append(vendor["row"])
                constructs.append(entry)
        statements.append(
            {
                "label": statement.get("label"),
                "statement": statement["statement"],
                "line": statement["line"],
                "constructs": constructs,
            }
        )
    return {"sample": sample, "target": target, "statements": statements}


def record_explain(command: list[str], samples: list[Program], targets: list[str], out: Path, root: Path,
                   log: list[str]) -> None:

    for sample in samples:
        result = run(command, "explain", rel(sample.program, root), "--target", ",".join(targets), "--json", cwd=root)
        if result.status != 0:
            raise SystemExit(f"vecdsl explain failed for {sample.name}: {result.stderr}")
        document = json.loads(result.stdout)
        log.append(f"explain {sample.name}: {len(document['statements'])} statements")
        for target in targets:
            write_json(out / sample.name / target / "explain.json", project_explain(document, sample.name, target))


def record_coverage(command: list[str], targets: list[str], out: Path, root: Path, log: list[str]) -> None:

    summary = run(command, "coverage", "--json")
    if summary.status != 0:
        raise SystemExit(f"vecdsl coverage failed: {summary.stderr}")
    write_json(out / "coverage" / "summary.json", json.loads(summary.stdout))
    index = []
    for target in targets:
        rows = run(command, "coverage", "--target", target, "--json")
        if rows.status != 0:
            raise SystemExit(f"vecdsl coverage --target {target} failed: {rows.stderr}")
        parsed = json.loads(rows.stdout)
        write_json(out / "coverage" / f"{target}.json", parsed)
        file = load_json(root / INDEX_DIR / f"{target}.json")
        index.append({"vendor": file["vendor"], "source": file["source"], "sourceSha256": file["sourceSha256"],
                      "rows": file["rows"]})
        log.append(f"coverage {target}: {len(parsed)} rows")
    write_json(out / "coverage" / "index.json", index)


def record_programs(command: list[str], programs: Path, out: Path, log: list[str]) -> None:
    """For every program of programs/<check>/: `<stem>.check.json` (`vecdsl check` of the program as written) and, for a
    folder whose expected.json lists `irVersions`, `ir-<v>.json` (`vecdsl ir` of program.vecDSL, with its
    `"vecdsl-ir"` value replaced by v)."""
    for folder in sorted(p for p in programs.iterdir() if p.is_dir()):
        for source in sorted(folder.glob("*.vecDSL")):
            result = run(command, "check", "--json", str(source))
            text = run(command, "check", str(source))
            if result.status > 1 or text.status > 1:
                raise SystemExit(f"vecdsl check failed for {source}: {result.stderr}{text.stderr}")
            errors = json.loads(result.stdout)["diagnostics"]
            warnings = [i for i in parse_issues(text.stdout).get(source.stem, []) if i["severity"] != "error"]
            write_json(out / folder.name / f"{source.stem}.check.json",
                       {"program": source.name, "status": result.status, "errors": errors, "warnings": warnings})
            log.append(f"programs {folder.name}/{source.name}: check status {result.status}, "
                       f"{len(errors)} errors, {len(warnings)} warnings")
        expected = load_json(folder / "expected.json")
        versions = expected.get("irVersions") or []
        if versions:
            ir = run(command, "ir", str(folder / "program.vecDSL"))
            if ir.status != 0:
                raise SystemExit(f"vecdsl ir failed for {folder.name}: {ir.stderr}")
            found = re.search(r'"vecdsl-ir": "[0-9.]+"', ir.stdout)  # the IR version the toolchain writes
            marker = found.group(0) if found else '"vecdsl-ir": "1.0"'
            if marker not in ir.stdout:
                raise SystemExit(f"vecdsl ir of {folder.name} has no {marker}")
            for version in versions:
                text_out = ir.stdout.replace(marker, f'"vecdsl-ir": "{version}"', 1)
                target = out / folder.name / f"ir-{version}.json"
                target.parent.mkdir(parents=True, exist_ok=True)
                with target.open("w", encoding="utf-8", newline="\n") as handle:
                    handle.write(text_out.replace("\r\n", "\n"))
            log.append(f"programs {folder.name}: IR documents {', '.join(versions)}")


def record(command: list[str], out: Path, root: Path = ROOT) -> list[str]:
    """Record every expected file into `out`; returns a log of the runs."""
    log: list[str] = []
    programs = corpus(root)
    samples = [p for p in programs if p.valid]
    targets = vendors(root)
    for program in programs:
        write_json(out / program.name / "program.json", program_json(program, root))
    record_check(command, samples, targets, out, log)
    record_explain(command, samples, targets, out, root, log)
    record_coverage(command, targets, out, root, log)
    return log


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--jar", help="the vecdsl-cli jar (ci/build-cli.sh writes vecdsl-cli/target/vecdsl-cli.jar)")
    parser.add_argument("--vecdsl", help="the vecdsl command line instead of --jar (words separated by spaces)")
    parser.add_argument("--out", type=Path, default=KIT / "expected", help="output folder (default vdbc-tck/expected)")
    parser.add_argument("--programs-out", type=Path, default=KIT / "programs",
                        help="output folder of the recorded program files (default vdbc-tck/programs)")
    args = parser.parse_args(argv)
    command = vecdsl_command(args.jar, args.vecdsl)
    log = record(command, args.out)
    record_programs(command, KIT / "programs", args.programs_out, log)
    for line in log:
        print(line)
    return 0


if __name__ == "__main__":
    sys.exit(main())
