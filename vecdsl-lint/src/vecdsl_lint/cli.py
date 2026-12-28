"""The `vecdsl-lint` command."""

from __future__ import annotations

import argparse
import fnmatch
import json
import os
import sys
from pathlib import Path
from typing import Sequence

from . import __version__
from .check import FileResult, check_file
from .extract import HOSTS
from .report import as_json, sarif, text
from .toolchain import Toolchain, ToolchainError

DEFAULT_EXCLUDES = ("node_modules", ".git", ".venv*", "venv", "__pycache__", "target", "out", "out-test", "build",
                    "dist", ".mypy_cache", ".pytest_cache", ".vscode-test")
_RANK = {"information": 0, "warning": 1, "error": 2}


class UsageError(Exception):
    pass


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="vecdsl-lint",
        description="Checks the vecDSL programs embedded in Python, TypeScript, JavaScript and Java string literals "
                    "(rules: EMBEDDING.md) with the vecDSL toolchain.")
    parser.add_argument("paths", nargs="+", help="files and folders (.py .ts .tsx .mts .cts .js .mjs .cjs .jsx .java)")
    parser.add_argument("--jar", help="vecdsl-cli.jar (default: the environment variable VECDSL_CLI_JAR)")
    parser.add_argument("--target", help="also report VC001 to VC004 for this vendor id, as VDBC prepare would")
    parser.add_argument("--fail-on", choices=("error", "warning", "information", "never"), default="error",
                        help="exit 1 when a finding has at least this severity (default: error)")
    parser.add_argument("--json", metavar="FILE", help="write the JSON report to FILE ('-': standard output)")
    parser.add_argument("--sarif", metavar="FILE", help="write a SARIF 2.1.0 log to FILE ('-': standard output)")
    parser.add_argument("--exclude", action="append", default=[], metavar="GLOB",
                        help="skip files and folders whose name matches (repeatable; added to the defaults)")
    parser.add_argument("--list", action="store_true",
                        help="only list the fragments (no toolchain, exit 0 unless the arguments are wrong)")
    parser.add_argument("--quiet", action="store_true", help="no text report on standard output")
    parser.add_argument("--version", action="version", version=f"vecdsl-lint {__version__}")
    return parser


def _display(path: Path, root: Path) -> str:
    try:
        return path.resolve().relative_to(root.resolve()).as_posix()
    except ValueError:
        return path.as_posix()


def collect(paths: Sequence[str], excludes: Sequence[str]) -> list[Path]:
    """The host files named or found under the folders named, in a stable order."""
    patterns = tuple(DEFAULT_EXCLUDES) + tuple(excludes)

    def skipped(name: str) -> bool:
        return any(fnmatch.fnmatch(name, pattern) for pattern in patterns)

    found: list[Path] = []
    for raw in paths:
        path = Path(raw)
        if path.is_file():
            if path.suffix.lower() not in HOSTS:
                raise UsageError(f"not a host file (.py .ts .tsx .mts .cts .js .mjs .cjs .jsx .java): {raw}")
            found.append(path)
        elif path.is_dir():
            for folder, dirs, files in os.walk(path):
                dirs[:] = sorted(d for d in dirs if not skipped(d))
                for name in sorted(files):
                    if Path(name).suffix.lower() in HOSTS and not skipped(name):
                        found.append(Path(folder) / name)
        else:
            raise UsageError(f"no such file or folder: {raw}")
    unique: dict[str, Path] = {}
    for path in found:
        unique.setdefault(str(path.resolve()), path)
    return list(unique.values())


def _write(destination: str, content: str) -> None:
    if destination == "-":
        # JSON and SARIF are UTF-8 (RFC 8259 section 8.1, SARIF 2.1.0 section 3.1), whatever the console's code page:
        # on Windows sys.stdout encodes with the ANSI code page (cp1252 writes "é" as the single byte 0xE9), which a
        # reader of the JSON cannot decode. So the bytes go to the binary stream, with LF line ends as in a file.
        buffer = getattr(sys.stdout, "buffer", None)
        if buffer is None:
            sys.stdout.write(content)
            return
        sys.stdout.flush()
        buffer.write(content.encode("utf-8"))
        buffer.flush()
    else:
        Path(destination).write_text(content, encoding="utf-8", newline="\n")


def run(argv: Sequence[str] | None = None) -> int:
    parser = _parser()
    try:
        args = parser.parse_args(argv)
    except SystemExit as exit_:
        return 0 if exit_.code == 0 else 2
    root = Path.cwd()
    try:
        files = collect(args.paths, args.exclude)
    except UsageError as error:
        print(f"vecdsl-lint: {error}", file=sys.stderr)
        return 2
    results: list[FileResult] = []
    if args.list:
        for path in files:
            result = check_file(path, _display(path, root), None, None)
            results.append(result)
            for fragment in result.fragments:
                (line, column), _ = fragment.literal_positions()
                state = (" (vecdsl-lint: ignore, not checked)" if fragment.suppressed
                         else "" if fragment.checked else " (assembled at run time, not checked)")
                print(f"{result.display}:{line}:{column}: {fragment.form.value}{state}")
        return 0
    jar = args.jar or os.environ.get("VECDSL_CLI_JAR")
    if not jar:
        print("vecdsl-lint: give --jar <vecdsl-cli.jar> or set VECDSL_CLI_JAR", file=sys.stderr)
        return 2
    try:
        with Toolchain(jar) as toolchain:
            if args.target is not None and args.target not in toolchain.targets():
                print(f"vecdsl-lint: unknown target {args.target}; targets: {', '.join(toolchain.targets())}",
                      file=sys.stderr)
                return 2
            for path in files:
                results.append(check_file(path, _display(path, root), toolchain, args.target))
    except ToolchainError as error:
        print(f"vecdsl-lint: {error}", file=sys.stderr)
        return 2
    if not args.quiet and args.json != "-" and args.sarif != "-":
        sys.stdout.write(text(results))
    if args.json:
        _write(args.json, json.dumps(as_json(results, args.target), indent=2, ensure_ascii=False) + "\n")
    if args.sarif:
        _write(args.sarif, json.dumps(sarif(results, root), indent=2, ensure_ascii=False) + "\n")
    if args.fail_on == "never":
        return 0
    threshold = _RANK[args.fail_on]
    worst = max((_RANK.get(f.severity, 1) for r in results for f in r.findings), default=-1)
    return 1 if worst >= threshold else 0


def main() -> None:
    try:
        status = run()
    except KeyboardInterrupt:
        status = 2
    except Exception as error:  # noqa: BLE001 - an internal failure is exit status 2, never 1
        print(f"vecdsl-lint: internal error: {type(error).__name__}: {error}", file=sys.stderr)
        status = 2
    sys.exit(status)
