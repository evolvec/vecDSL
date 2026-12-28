#!/usr/bin/env python3
"""Run the VDBC technology compatibility kit against a host adapter, list its checks, or check its expected files.

Usage:
  python vdbc-tck/run_tck.py --list
  python vdbc-tck/run_tck.py --host <h> --adapter "<command>" --level core|execute [--target t] [--check id]
                             [--url <connection URL>] [--host-option key=value ...] [--out DIR]
  python vdbc-tck/run_tck.py --check-expected --jar <vecdsl-cli jar>

Exit status: 0 no failure; 1 a check failed (or an expected file is not reproducible); 2 usage or protocol error.
"""

from __future__ import annotations

import argparse
import json
import os
import shlex
import subprocess
import sys
import tempfile
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import IO, Any

if sys.version_info < (3, 11):
    sys.exit("run_tck.py needs Python 3.11 or later")
sys.path.insert(0, str(Path(__file__).resolve().parent))

from tcklib.cases import Case, build  # noqa: E402
from tcklib.checks import SELF_CHECKS, Check, parse_checks_md  # noqa: E402
from tcklib.common import CHECKS_MD, KIT, KIT_VERSION, ROOT, VDBC_VERSION, read_text, vecdsl_command  # noqa: E402
from tcklib.compare import compare  # noqa: E402

sys.path.insert(0, str(Path(__file__).resolve().parent / "tools"))
import pending_fixture  # noqa: E402 - the synthetic coverage index of VC002

PROTOCOL = 1
STATUSES = ("pass", "fail", "skip")


class ProtocolError(Exception):
    """The adapter broke the protocol of ADAPTER.md."""


def load_checks() -> list[Check]:
    checks, _ = parse_checks_md(read_text(ROOT / CHECKS_MD))
    return checks


def list_checks() -> int:
    text = read_text(ROOT / CHECKS_MD)
    checks, self_ids = parse_checks_md(text)
    for check in checks:
        status = ", ".join(f"{h} {s}" for h, s in check.status.items())
        print(f"{check.id}\t{check.level}\t{status}")
    for self_check in SELF_CHECKS:
        print(f"{self_check.id}\tkit\timplemented")
    by_level: dict[str, int] = {}
    for check in checks:
        by_level[check.level] = by_level.get(check.level, 0) + 1
    levels = ", ".join(f"{k} {v}" for k, v in by_level.items())
    print(f"{len(checks)} checks from vdbc/TRACEABILITY.md ({levels}); {len(self_ids)} kit self-checks")
    return 0


@dataclass
class Outcome:
    case: str
    status: str
    reason: str = ""
    differences: list[str] = field(default_factory=list)


@dataclass
class CheckReport:
    id: str
    level: str
    outcomes: list[Outcome] = field(default_factory=list)

    def count(self, status: str) -> int:
        return sum(1 for o in self.outcomes if o.status == status)


def split_command(command: str, windows: bool = os.name == "nt") -> list[str]:
    """The words of an adapter command line. On Windows shlex keeps backslashes (posix=False) but also the quotes
    around a word: they are removed here, so that a quoted program or class path holding a space is one word
    (BE_SPLIT_COMMAND, D35)."""
    if not windows:
        return shlex.split(command)
    words = shlex.split(command, posix=False)
    return [w[1:-1] if len(w) >= 2 and w[0] == w[-1] == '"' else w for w in words]


class Adapter:
    """The adapter process: one JSON object per line on standard input and standard output."""

    def __init__(self, command: str, log: Path, env: dict[str, str] | None = None) -> None:  # env
        words = split_command(command)
        self.log = log.open("w", encoding="utf-8")
        self.process = subprocess.Popen(
            words, cwd=ROOT, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=self.log,
            text=True, encoding="utf-8", bufsize=1, env=env,
        )

    def send(self, message: dict[str, Any]) -> None:
        stdin: IO[str] | None = self.process.stdin
        if stdin is None:
            raise ProtocolError("adapter has no standard input")
        try:
            stdin.write(json.dumps(message, ensure_ascii=False) + "\n")
            stdin.flush()
        except (BrokenPipeError, OSError) as error:
            raise ProtocolError(f"adapter closed its input ({error})") from error

    def receive(self) -> dict[str, Any]:
        stdout: IO[str] | None = self.process.stdout
        if stdout is None:
            raise ProtocolError("adapter has no standard output")
        line = stdout.readline()
        if not line:
            raise ProtocolError(f"adapter exited (status {self.process.poll()}) before answering")
        try:
            value = json.loads(line)
        except json.JSONDecodeError as error:
            raise ProtocolError(f"adapter wrote a line that is not JSON: {line[:200]!r}") from error
        if not isinstance(value, dict):
            raise ProtocolError(f"adapter wrote a JSON value that is not an object: {line[:200]!r}")
        return value

    def close(self) -> int:
        try:
            self.send({"type": "shutdown"})
            answer = self.receive()
            if answer.get("type") != "bye":
                raise ProtocolError(f"expected bye, got {answer.get('type')!r}")
        finally:
            if self.process.stdin:
                self.process.stdin.close()
            try:
                status = self.process.wait(timeout=30)
            except subprocess.TimeoutExpired:
                self.process.kill()
                status = self.process.wait()
            self.log.close()
        return status


def run_case(adapter: Adapter, case: Case, host: str, level: str) -> Outcome:
    if case.runner_skip:
        return Outcome(case.case, "skip", case.runner_skip)
    adapter.send({"type": "case", "check": case.check, "case": case.case, "host": host, "level": level,
                  "kitData": case.kit_data, "inputs": case.inputs, "observe": case.observe})
    answer = adapter.receive()
    if answer.get("type") != "result" or answer.get("check") != case.check or answer.get("case") != case.case:
        raise ProtocolError(f"expected the result of {case.check} {case.case}, got {json.dumps(answer)[:200]}")
    status = answer.get("status")
    if status not in STATUSES:
        raise ProtocolError(f"{case.check} {case.case}: status {status!r} is not pass, fail or skip")
    reason = str(answer.get("reason") or "")
    if status == "skip":
        if not reason:
            raise ProtocolError(f"{case.check} {case.case}: a skip needs a reason")
        return Outcome(case.case, "skip", reason)
    differences: list[str] = []
    observed = answer.get("observed")
    if case.kit_data:
        if not isinstance(observed, dict):
            return Outcome(case.case, "fail", "no observed values", ["the adapter reported no observed values"])
        differences = compare(case.expect, observed)
    if status == "fail":
        return Outcome(case.case, "fail", reason or "the adapter reported a failure", differences)
    if differences:
        return Outcome(case.case, "fail", "observed values differ from the expected ones", differences)
    return Outcome(case.case, "pass", reason)


def write_reports(reports: list[CheckReport], out: Path, host: str, level: str, adapter: dict[str, Any],
                  seconds: float) -> tuple[Path, Path]:
    out.mkdir(parents=True, exist_ok=True)
    totals = {s: sum(r.count(s) for r in reports) for s in STATUSES}
    cases = sum(len(r.outcomes) for r in reports)
    document = {
        "kit": KIT_VERSION, "vdbc": VDBC_VERSION, "host": host, "level": level, "adapter": adapter,
        "seconds": round(seconds, 1),
        "totals": {"checks": len(reports), "cases": cases, **totals},
        "checks": [
            {"id": r.id, "level": r.level, "cases": len(r.outcomes), "pass": r.count("pass"),
             "fail": r.count("fail"), "skip": r.count("skip"),
             "outcomes": [o.__dict__ for o in r.outcomes if o.status != "pass"]}
            for r in reports
        ],
    }
    json_path = out / f"report-{host}-{level}.json"
    md_path = out / f"report-{host}-{level}.md"
    with json_path.open("w", encoding="utf-8", newline="\n") as handle:
        handle.write(json.dumps(document, indent=2, ensure_ascii=False) + "\n")
    lines = [
        f"# VDBC TCK report: host {host}, level {level}",
        "",
        f"Kit {KIT_VERSION}, VDBC {VDBC_VERSION}, adapter {adapter.get('adapter', '?')} "
        f"{adapter.get('version', '')}".rstrip() + f", {seconds:.1f} s.",
        "",
        f"{len(reports)} checks, {cases} cases: {totals['pass']} passed, {totals['fail']} failed, "
        f"{totals['skip']} skipped.",
        "",
        "| check | level | cases | pass | fail | skip | note |",
        "|---|---|---|---|---|---|---|",
    ]
    for r in reports:
        notes = sorted({o.reason for o in r.outcomes if o.status != "pass" and o.reason})
        note = "; ".join(notes)[:160]
        lines.append(f"| {r.id} | {r.level} | {len(r.outcomes)} | {r.count('pass')} | {r.count('fail')} | "
                     f"{r.count('skip')} | {note} |")
    failures = [(r.id, o) for r in reports for o in r.outcomes if o.status == "fail"]
    if failures:
        lines += ["", "## Failures", ""]
        for check_id, outcome in failures[:200]:
            lines.append(f"- {check_id} {outcome.case}: {outcome.reason}")
            for difference in outcome.differences[:5]:
                lines.append(f"  - {difference}")
    with md_path.open("w", encoding="utf-8", newline="\n") as handle:
        handle.write("\n".join(lines) + "\n")
    return md_path, json_path


def run_kit(args: argparse.Namespace) -> int:
    checks = [c for c in load_checks() if c.runs_at(args.level)]
    if args.check:
        checks = [c for c in checks if c.id in args.check]
        unknown = sorted(set(args.check) - {c.id for c in load_checks()})
        if unknown:
            print(f"unknown check: {', '.join(unknown)}", file=sys.stderr)
            return 2
        if not checks:
            print(f"no check {', '.join(args.check)} at level {args.level}", file=sys.stderr)
            return 2
    host_options = dict(option.split("=", 1) for option in args.host_option)
    targets = args.target or None
    out: Path = args.out
    out.mkdir(parents=True, exist_ok=True)
    started = time.monotonic()
    adapter = Adapter(args.adapter, out / f"adapter-{args.host}.log")
    reports: list[CheckReport] = []
    hello: dict[str, Any] = {}
    # The checks of pending_fixture.FIXTURE_CHECKS run in a second adapter whose toolchain and core read the
    # synthetic coverage index (VC002 without a pending row); it starts with the first such check
    fixture: list[Adapter] = []

    def adapter_of(check_id: str) -> Adapter:
        if check_id not in pending_fixture.FIXTURE_CHECKS:
            return adapter
        if not fixture:
            env = {**os.environ, pending_fixture.OVERLAY_ENV: str(pending_fixture.write(out / "fixtures" / "pending"))}
            fixture.append(Adapter(args.adapter, out / f"adapter-{args.host}-fixture.log", env))
            fixture[0].send({"type": "hello", "kit": KIT_VERSION, "protocol": PROTOCOL, "vdbc": VDBC_VERSION,
                             "root": str(ROOT), "host": args.host, "level": args.level, "hostOptions": host_options})
            if fixture[0].receive().get("type") != "hello":
                raise ProtocolError("the fixture adapter did not answer hello")
        return fixture[0]
    try:
        adapter.send({"type": "hello", "kit": KIT_VERSION, "protocol": PROTOCOL, "vdbc": VDBC_VERSION,
                      "root": str(ROOT), "host": args.host, "level": args.level, "hostOptions": host_options})
        hello = adapter.receive()
        if hello.get("type") != "hello" or hello.get("protocol") != PROTOCOL:
            raise ProtocolError(f"expected hello with protocol {PROTOCOL}, got {json.dumps(hello)[:200]}")
        for check in checks:
            report = CheckReport(check.id, check.level)
            not_applicable = check.status.get(args.host) == "not applicable"
            for case in build(check.id, targets):
                if not_applicable:
                    case.runner_skip = f"not applicable to host {args.host} (CHECKS.md)"
                if args.url and check.level != "Core":
                    case.inputs["connection"] = args.url
                case.inputs["hostOptions"] = host_options
                report.outcomes.append(run_case(adapter_of(check.id), case, args.host, args.level))
            reports.append(report)
        if fixture and fixture[0].close() != 0:
            raise ProtocolError("the fixture adapter exited with an error status")
        status = adapter.close()
        if status != 0:
            raise ProtocolError(f"adapter exited with status {status}")
    except ProtocolError as error:
        print(f"protocol error: {error}", file=sys.stderr)
        if adapter.process.poll() is None:
            adapter.process.kill()
        return 2
    seconds = time.monotonic() - started
    md_path, json_path = write_reports(reports, out, args.host, args.level, hello, seconds)
    totals = {s: sum(r.count(s) for r in reports) for s in STATUSES}
    cases = sum(len(r.outcomes) for r in reports)
    print(f"{len(reports)} checks, {cases} cases: {totals['pass']} passed, {totals['fail']} failed, "
          f"{totals['skip']} skipped ({seconds:.1f} s)")
    print(f"report: {md_path.relative_to(ROOT).as_posix() if md_path.is_relative_to(ROOT) else md_path}, "
          f"{json_path.name}")
    return 1 if totals["fail"] else 0


def check_expected(args: argparse.Namespace) -> int:
    """Re-record every expected file and every recorded program file with the toolchain and compare byte for byte."""
    sys.path.insert(0, str(KIT / "tools"))
    import record_expected

    command = vecdsl_command(args.jar, args.vecdsl)
    with tempfile.TemporaryDirectory(prefix="vdbc-tck-expected-") as tmp:
        fresh = Path(tmp) / "expected"
        fresh_programs = Path(tmp) / "programs"
        log = record_expected.record(command, fresh)
        record_expected.record_programs(command, KIT / "programs", fresh_programs, log)
        differences: list[str] = []
        compared = 0
        for name, current_root, fresh_root, pattern in (
            ("expected", KIT / "expected", fresh, "**/*.json"),
            ("programs", KIT / "programs", fresh_programs, "**/*.json"),
        ):
            current_files = {p.relative_to(current_root).as_posix() for p in current_root.glob(pattern)}
            fresh_files = {p.relative_to(fresh_root).as_posix() for p in fresh_root.glob(pattern)}
            if name == "programs":
                current_files = {f for f in current_files if not f.endswith("/expected.json")}
            else:
                # results.json files are recorded from a vendor run (tools/record_results.py), not by the toolchain
                current_files = {f for f in current_files if not f.endswith("/results.json")}
            for missing in sorted(fresh_files - current_files):
                differences.append(f"{name}/{missing}: missing (the toolchain writes it)")
            for extra in sorted(current_files - fresh_files):
                differences.append(f"{name}/{extra}: not written by the toolchain")
            for common in sorted(current_files & fresh_files):
                compared += 1
                if (current_root / common).read_bytes().replace(b"\r\n", b"\n") != (fresh_root / common).read_bytes():
                    differences.append(f"{name}/{common}: differs from the toolchain's output")
    print(f"{compared} files compared with the toolchain's output, {len(differences)} differences")
    for difference in differences[:50]:
        print(f"  {difference}")
    if len(differences) > 50:
        print(f"  ... and {len(differences) - 50} more")
    return 1 if differences else 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--list", action="store_true", help="list every check of CHECKS.md")
    parser.add_argument("--check-expected", action="store_true",
                        help="prove that every expected file is reproduced by the toolchain")
    parser.add_argument("--jar", help="the vecdsl-cli jar for --check-expected")
    parser.add_argument("--vecdsl", help="the vecdsl command line instead of --jar (words separated by spaces)")
    parser.add_argument("--host", help="host name of the adapter: python, typescript, java (or any name)")
    parser.add_argument("--adapter", help="command that starts the host adapter")
    parser.add_argument("--level", choices=("core", "execute"), default="core")
    parser.add_argument("--target", action="append", default=[], help="restrict the cases to a target (repeatable)")
    parser.add_argument("--check", action="append", default=[], help="run one check id (repeatable)")
    parser.add_argument("--url", help="connection URL for Execute checks, for example vecdsl:duckdb::memory:")
    parser.add_argument("--host-option", action="append", default=[], help="key=value passed to the adapter")
    parser.add_argument("--out", type=Path, default=KIT / "work", help="report folder (default vdbc-tck/work)")
    args = parser.parse_args(argv)
    if args.list:
        return list_checks()
    if args.check_expected:
        return check_expected(args)
    if not args.host or not args.adapter:
        parser.print_usage(sys.stderr)
        print("run_tck.py: --host and --adapter are required to run the kit", file=sys.stderr)
        return 2
    return run_kit(args)


if __name__ == "__main__":
    sys.exit(main())
