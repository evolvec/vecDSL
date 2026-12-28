#!/usr/bin/env python3
"""Architecture conformance and driver thinness of VDBC (decision D38).

One command checks the rules of SPEC 3 and SPEC 9.4 that can be checked statically on every driver of the three hosts,
lists every vendor id and vendor branch in the three cores, measures the thinness of every driver, and compares the
measurement with the budget. It needs only Python 3.10 or later (no packages).

Usage (from the repository root):
  python tools/architecture/check.py                   # rules, core identity, budget; exit 1 on a violation
  python tools/architecture/check.py --metrics         # also print the metrics table (markdown)
  python tools/architecture/check.py --unplaced path/to/drivers --unplaced ...   # include unplaced drivers
  python tools/architecture/check.py --json out.json --markdown out.md   # write the full result
  python tools/architecture/check.py --write-baseline  # print a budget.json for the measured drivers (review it)

Exit status: 0 when every finding is allowed by the register and every driver is within its budget, 1 otherwise, 2 on
a usage error. Unplaced drivers are measured and checked but never fail the run (they are reported as unplaced).
"""

from __future__ import annotations

import argparse
import json
import math
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

from archcheck import core_identity, metrics, model, pending_phrase, rules  # noqa: E402

REGISTER = HERE / "exceptions.json"
CORE_REGISTER = HERE / "core-vendors.json"
BUDGET = HERE / "budget.json"


def budget_check(measured: list[metrics.Metrics], budget: dict) -> list[dict]:
    """Every driver within its budget entry; a driver without an entry within the host's ceilings for a new driver."""
    out = []
    for m in measured:
        entry = budget["drivers"].get(m.driver)
        host = budget["hosts"][m.host]
        limits = {k: entry[k] for k in ("hand_lines", "complexity_max")} if entry is not None else {
            "hand_lines": host["new_driver_hand_lines"], "complexity_max": host["new_driver_complexity_max"]}
        problems = []
        if m.hand_lines > limits["hand_lines"]:
            problems.append(f"hand-written lines {m.hand_lines} > budget {limits['hand_lines']}")
        if m.complexity_max > limits["complexity_max"]:
            problems.append(f"most complex function {m.complexity_max_in} = {m.complexity_max} > budget "
                            f"{limits['complexity_max']}")
        out.append({"driver": m.driver, "placed": m.placed, "budgeted": entry is not None, "limits": limits,
                    "problems": problems})
    return out


def baseline(measured: list[metrics.Metrics], budget: dict | None) -> dict:
    """budget.json for the measurement: per driver its lines plus the headroom (rounded up to ten) and its most complex
    function plus the complexity headroom; per host the Tukey upper fence of both for a new driver."""
    headroom = budget["headroom"] if budget else 0.10
    cc_headroom = budget["complexity_headroom"] if budget else 3
    drivers = {}
    for m in measured:
        drivers[m.driver] = {"hand_lines": int(math.ceil(m.hand_lines * (1 + headroom) / 10.0) * 10),
                             "complexity_max": m.complexity_max + cc_headroom,
                             "measured": {"hand_lines": m.hand_lines, "complexity_max": m.complexity_max},
                             **({} if m.placed else {"note": "unplaced at measurement"})}
    hosts = {}
    for host in model.HOSTS:
        hl, cc = metrics.summary(measured, host, "hand_lines"), metrics.summary(measured, host, "complexity_max")
        if hl:
            hosts[host] = {"new_driver_hand_lines": int(math.floor(hl["q3"] + 1.5 * hl["iqr"])),
                           "new_driver_complexity_max": int(math.floor(cc["q3"] + 1.5 * cc["iqr"]))}
    return {"decision": "D38", "headroom": headroom, "complexity_headroom": cc_headroom, "hosts": hosts,
            "drivers": drivers}


def markdown_table(measured: list[metrics.Metrics]) -> str:
    rows = ["| vendor | host | placed | hand-written lines | runtime lines | share generated | functions | CC total | "
            "CC max (function) | duplication | lines unique in the host |",
            "|---|---|---|---:|---:|---:|---:|---:|---|---:|---:|"]
    by = {(m.host, m.vendor): m for m in measured}
    for vendor in model.VENDORS:
        for host in model.HOSTS:
            m = by.get((host, vendor))
            if m is None:
                rows.append(f"| {vendor} | {host} | absent | | | | | | | | |")
                continue
            rows.append(f"| {vendor} | {host} | {'yes' if m.placed else 'unplaced'} | {m.hand_lines} | {m.runtime_lines}"
                        f" | {m.share_generated:.1%} | {m.functions} | {m.complexity} | {m.complexity_max} "
                        f"({m.complexity_max_in}) | {m.duplication:.1%} | {m.normalized_lines - m.duplicated_lines} |")
    rows.append("")
    rows.append("| host | drivers | hand-written lines median (IQR) | runtime lines median | share generated median | "
                "CC max median | duplication median | lines unique in the host, median | outliers (Tukey) |")
    rows.append("|---|---:|---|---:|---:|---:|---:|---:|---|")
    for host in model.HOSTS:
        group = [m for m in measured if m.host == host]
        if not group:
            continue
        hl = metrics.summary(measured, host, "hand_lines")
        out = sorted(set(metrics.outliers(measured, host, "hand_lines") + metrics.outliers(measured, host,
                                                                                            "complexity")))
        rows.append(f"| {host} | {len(group)} | {hl['median']:.0f} ({hl['q1']:.0f} to {hl['q3']:.0f}) | "
                    f"{metrics.summary(measured, host, 'runtime_lines')['median']:.0f} | "
                    f"{metrics.summary(measured, host, 'share_generated')['median']:.1%} | "
                    f"{metrics.summary(measured, host, 'complexity_max')['median']:.0f} | "
                    f"{metrics.summary(measured, host, 'duplication')['median']:.1%} | "
                    f"{metrics.summary(measured, host, 'unique_lines')['median']:.0f} | {', '.join(out) or 'none'} |")
    return "\n".join(rows) + "\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--repo", default=str(HERE.parents[1]), help="the repository root (default: two levels up)")
    parser.add_argument("--unplaced", action="append", default=[], help="a root with vdbc-<host>/drivers/<vendor> trees "
                                                                        "of unplaced drivers (repeatable)")
    parser.add_argument("--metrics", action="store_true", help="print the metrics table")
    parser.add_argument("--json", help="write the full result as JSON")
    parser.add_argument("--markdown", help="write the metrics table as markdown")
    parser.add_argument("--write-baseline", action="store_true", help="print budget entries for the measured drivers")
    parser.add_argument("--register", default=str(REGISTER))
    parser.add_argument("--core-register", default=str(CORE_REGISTER))
    parser.add_argument("--budget", default=str(BUDGET))
    args = parser.parse_args(argv)
    repo = Path(args.repo).resolve()
    if not (repo / "vdbc").is_dir():
        print(f"not a repository root: {repo}", file=sys.stderr)
        return 2
    drivers = model.discover(repo, [Path(u) for u in args.unplaced])
    findings = rules.check_all(repo, drivers)
    stale = rules.apply_register(findings, rules.load_register(Path(args.register)), {d.key for d in drivers})
    occurrences = core_identity.scan(repo)
    stale_core = core_identity.apply_register(occurrences, core_identity.load_register(Path(args.core_register)))
    measured = metrics.measure(drivers)
    budget = json.loads(Path(args.budget).read_text(encoding="utf-8")) if Path(args.budget).is_file() else None
    pending, phrase_allowed, phrase_failing = pending_phrase.check(repo)  # ARCH-PENDING-PHRASE
    part_rows, part_sources = pending_phrase.check_parts(repo)
    budgets = budget_check(measured, budget) if budget else []

    if args.write_baseline:
        print(json.dumps(baseline(measured, budget), indent=1, sort_keys=True))
        return 0

    placed = {d.key for d in drivers if d.placed}
    failing = [f for f in findings if f.allowed is None and f.driver in placed]
    unplaced_open = [f for f in findings if f.allowed is None and f.driver not in placed]
    core_failing = [o for o in occurrences if o.reason is None]
    budget_failing = [b for b in budgets if b["problems"] and b["placed"]]
    hosts = {h: sum(1 for d in drivers if d.host == h) for h in model.HOSTS}

    print(f"drivers: {len(drivers)} ({len(placed)} placed, {len(drivers) - len(placed)} unplaced); "
          + ", ".join(f"{h} {n}" for h, n in hosts.items()) + f"; absent: {14 * 3 - len(drivers)}")
    print(f"rule findings: {len(findings)} ({len(findings) - len(failing) - len(unplaced_open)} allowed by the register, "
          f"{len(failing)} violations, {len(unplaced_open)} on unplaced drivers)")
    for f in failing:
        print(f"  VIOLATION {f.rule} {f.file}:{f.line} [{f.symbol}] {f.message}")
    for f in unplaced_open:
        print(f"  unplaced  {f.rule} {f.file}:{f.line} [{f.symbol}] {f.message}")
    for entry in stale:
        print(f"  STALE register entry {entry['rule']} [{entry['symbol']}]: {entry['stale']}")
    print(f"core identity: {len(occurrences)} occurrences ({sum(1 for o in occurrences if o.kind == 'branch')} branches "
          f"on a vendor or target value, {sum(1 for o in occurrences if o.kind != 'branch')} vendor ids or SDK names), "
          f"{len(core_failing)} unjustified")
    for o in core_failing:
        print(f"  UNJUSTIFIED {o.file}:{o.line} {o.kind} {o.vendor}: {o.text}")
    for entry in stale_core:
        print(f"  STALE core register entry {entry['host']} {entry['file']} {entry['line']}")
    still = {vendor: n for vendor, n in pending.items() if n}
    print(f"pending phrase: {len(phrase_allowed) + len(phrase_failing)} occurrences of \"has no ... mapping yet\", "
          f"{len(phrase_allowed)} in vendors with pending rows ({', '.join(f'{v} {n}' for v, n in sorted(still.items())) or 'none'}), "
          f"{len(phrase_failing)} violations")
    for o in phrase_failing:
        print(f"  VIOLATION ARCH-PENDING-PHRASE {o.file}:{o.line} ({o.vendor} has no pending row) {o.text}")
    print(f"pending parts: {len(part_rows)} rows, {len(part_sources)} sources that say \"generation pending\"")
    for vendor, construct in part_rows:
        print(f"  VIOLATION ARCH-PENDING-PHRASE {vendor}: the row {construct} is pending in part")
    for o in part_sources:
        print(f"  VIOLATION ARCH-PENDING-PHRASE {o.file}:{o.line} {o.text}")
    print(f"budget: {len(budgets)} drivers, {len(budget_failing)} over budget")
    for b in budget_failing:
        print(f"  OVER BUDGET {b['driver']}: {'; '.join(b['problems'])}")
    for b in budgets:
        if b["problems"] and not b["placed"]:
            print(f"  unplaced over the new-driver budget {b['driver']}: {'; '.join(b['problems'])}")
    table = markdown_table(measured)
    if args.metrics:
        print()
        print(table)
    if args.markdown:
        Path(args.markdown).write_text(table, encoding="utf-8", newline="\n")
    if args.json:
        report = json.dumps({
            "drivers": [{"key": d.key, "placed": d.placed, "hand": [d.rel(p) for p in d.hand],
                         "runtime": [d.rel(p) for p in d.runtime]} for d in drivers],
            "findings": [f.as_dict() for f in findings], "stale_register": stale,
            "core": [o.as_dict() for o in occurrences], "stale_core_register": stale_core,
            "metrics": [m.as_dict() for m in measured], "budget": budgets,
        }, indent=1)
        Path(args.json).write_text(report, encoding="utf-8", newline="\n")
    if budget is None:
        print(f"  NO BUDGET: {args.budget} is missing (write one with --write-baseline and review it)")
    ok = (not failing and not stale and not core_failing and not stale_core and not budget_failing and budget is not None
          and not phrase_failing and not part_rows and not part_sources)
    print("architecture: PASS" if ok else "architecture: FAIL")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
