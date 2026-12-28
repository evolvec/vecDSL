#!/usr/bin/env python3
"""The Gate 3 table: per vendor the TCK run of record at level VDBC Execute in the Python host (cases, passed, failed,
skipped, consecutive runs, date, server image digest or engine/SDK version), from gate3_runs.json next to this file.

Usage (from the repository root):
  python vdbc-tck/tools/gate3_table.py [--out FILE]
      print the table (Markdown), and write it to FILE too
  python vdbc-tck/tools/gate3_table.py --fill VENDOR RUN_FOLDER [RUN_FOLDER ...] [--sdk TEXT | --digest TEXT] [--out FILE]
      replace the vendor's row from the report-python-execute.json of each run folder (the first is the run of record;
      `runs` counts the folders whose totals equal it, later runs narrowed by --check are named in the note), then print

Standard library only."""
from __future__ import annotations

import argparse
import datetime
import json
import sys
from pathlib import Path

DATA = Path(__file__).resolve().parent / "gate3_runs.json"


def totals(folder: Path) -> tuple[dict[str, int], int, str]:
    report = folder / "report-python-execute.json"
    document = json.loads(report.read_text(encoding="utf-8"))
    t = document["totals"]
    day = datetime.datetime.fromtimestamp(report.stat().st_mtime).strftime("%Y-%m-%d")
    return ({"cases": t.get("cases", 0), "passed": t.get("pass", 0), "failed": t.get("fail", 0),
             "skipped": t.get("skip", 0)}, len(document.get("checks", [])), day)


def fill(rows: list[dict], vendor: str, folders: list[Path], version: str | None) -> None:
    row = next((r for r in rows if r["vendor"] == vendor), None)
    if row is None:
        raise SystemExit(f"no row for {vendor}")
    first, checks, day = totals(folders[0])
    same, narrowed = 1, []
    for folder in folders[1:]:
        other, other_checks, _ = totals(folder)
        if other == first:
            same += 1
        else:
            narrowed.append(f"{folder.name}: {other['cases']} cases, {other['passed']} passed, {other['failed']} failed, "
                            f"{other['skipped']} skipped ({other_checks} checks)")
    row.update(first)
    row["runs"] = same
    row["date"] = day
    if version:
        row["version"] = version.strip()
    row["note"] = "; ".join(narrowed)
    print(f"{vendor}: {first['cases']} cases, {first['passed']} passed, {first['failed']} failed, {first['skipped']} "
          f"skipped ({checks} checks), {same} run(s) with these totals" + (f"; other runs: {row['note']}" if narrowed else ""))


def table(rows: list[dict]) -> str:
    lines = ["| vendor | engine | cases | passed | failed | skipped | runs | date | image digest or version | note |",
             "|---|---|---|---|---|---|---|---|---|---|"]
    for r in rows:
        lines.append(f"| {r['vendor']} | {r['engine']} | {r['cases']} | {r['passed']} | {r['failed']} | {r['skipped']} | "
                     f"{r['runs']} | {r['date']} | {r['version']} | {r['note']} |")
    failed = sum(1 for r in rows if r["failed"])
    lines.append("")
    lines.append(f"{len(rows)} vendors; {len(rows) - failed} with 0 failed in the run of record"
                 + (f"; with failures: {', '.join(r['vendor'] for r in rows if r['failed'])}" if failed else ""))
    return "\n".join(lines) + "\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--fill", nargs="+", metavar=("VENDOR", "RUN_FOLDER"))
    parser.add_argument("--sdk")
    parser.add_argument("--digest")
    parser.add_argument("--out", type=Path)
    args = parser.parse_args(argv)
    data = json.loads(DATA.read_text(encoding="utf-8"))
    if args.fill:
        if len(args.fill) < 2:
            parser.error("--fill needs a vendor and at least one run folder")
        fill(data["rows"], args.fill[0], [Path(f) for f in args.fill[1:]], args.digest or args.sdk)
        DATA.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8", newline="\n")
    text = table(data["rows"])
    sys.stdout.write(text)
    if args.out:
        args.out.write_text(text, encoding="utf-8", newline="\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
