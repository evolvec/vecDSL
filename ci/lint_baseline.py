#!/usr/bin/env python3
"""Runs ruff or shellcheck on the tracked files and compares the findings with the tool's baseline.

  python ci/lint_baseline.py ruff            exit 1 on a finding that ci/ruff_baseline.jsonl does not hold, and on an
                                             entry that no finding uses any more
  python ci/lint_baseline.py shellcheck      the same with ci/shellcheck_baseline.jsonl
  python ci/lint_baseline.py ruff --prune    removes the entries that no finding uses; it never adds one
  python ci/lint_baseline.py ruff --rewrite  writes the baseline from the findings (after a new version of the linter)

A baseline entry is a rule, a path, the stripped source line and how often the finding occurs there, so it survives a
change elsewhere in the file. The rules are in ruff.toml and .shellcheckrc, the versions in ci/requirements-lint.txt.
The linter is taken from the environment of the Python that runs this script, else from the PATH. Standard library
only; Python 3.10 or later.
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import sysconfig
from collections import Counter
from dataclasses import dataclass
from pathlib import Path

BATCH = 100
"""Files per call: Windows limits a command line to 32767 characters."""


@dataclass(frozen=True)
class Finding:
    rule: str
    path: str
    line: int
    text: str
    message: str

    @property
    def key(self) -> tuple[str, str, str]:
        return self.rule, self.path, self.text


def tracked(root: Path, *patterns: str) -> list[str]:
    out = subprocess.run(["git", "-C", str(root), "ls-files", "-z", "--", *patterns], capture_output=True, check=True)
    return [p for p in out.stdout.decode("utf-8").split("\0") if p and (root / p).is_file()]


def executable(name: str) -> str:
    suffix = ".exe" if os.name == "nt" else ""
    beside = Path(sysconfig.get_path("scripts")) / f"{name}{suffix}"
    found = str(beside) if beside.is_file() else shutil.which(name)
    if not found:
        raise SystemExit(f"{name} is not installed: python -m pip install -r ci/requirements-lint.txt")
    return found


def call(root: Path, command: list[str], files: list[str]) -> list[dict]:
    """The findings of a linter that prints JSON; it exits with 0 (clean) or 1 (findings), anything else is an error."""
    rows: list[dict] = []
    for start in range(0, len(files), BATCH):
        run = subprocess.run([*command, *files[start:start + BATCH]], cwd=root, capture_output=True)
        if run.returncode not in (0, 1):
            raise SystemExit(f"{Path(command[0]).name} failed with exit status {run.returncode}: "
                             f"{run.stderr.decode('utf-8', 'replace').strip()}")
        document = json.loads(run.stdout or b"[]")
        rows += document["comments"] if isinstance(document, dict) else document
    return rows


def source_line(root: Path, path: str, line: int) -> str:
    lines = (root / path).read_text(encoding="utf-8", errors="replace").splitlines()
    return lines[line - 1].strip() if 0 < line <= len(lines) else ""


def ruff(root: Path) -> list[Finding]:
    command = [executable("ruff"), "check", "--config", "ruff.toml", "--no-cache", "--output-format", "json"]
    found = []
    for row in call(root, command, tracked(root, "*.py")):
        path = Path(row["filename"]).resolve().relative_to(root).as_posix()
        line = row["location"]["row"]
        found.append(Finding(row["code"] or "syntax", path, line, source_line(root, path, line), row["message"]))
    return found


def shellcheck(root: Path) -> list[Finding]:
    files = tracked(root, "*.sh", ".github/governance/hooks/*")
    found = []
    for row in call(root, [executable("shellcheck"), "--format", "json1"], files):
        path, line = Path(row["file"]).as_posix(), row["line"]
        found.append(Finding(f"SC{row['code']}", path, line, source_line(root, path, line), row["message"]))
    return found


LINTERS = {"ruff": ruff, "shellcheck": shellcheck}


def load(path: Path) -> Counter[tuple[str, str, str]]:
    entries: Counter[tuple[str, str, str]] = Counter()
    if path.is_file():
        for row in path.read_text(encoding="utf-8").splitlines():
            if row.strip():
                entry = json.loads(row)
                entries[entry["rule"], entry["path"], entry["line_text"]] += entry.get("count", 1)
    return entries


def save(path: Path, entries: Counter[tuple[str, str, str]]) -> None:
    rows = []
    for (rule, name, text), count in sorted(entries.items(), key=lambda item: (item[0][1], item[0][0], item[0][2])):
        if count > 0:
            entry = {"rule": rule, "path": name, "line_text": text, **({"count": count} if count > 1 else {})}
            rows.append(json.dumps(entry, ensure_ascii=False) + "\n")
    path.write_text("".join(rows), encoding="utf-8", newline="\n")


def compare(found: list[Finding], baseline: Counter[tuple[str, str, str]]
            ) -> tuple[list[Finding], Counter[tuple[str, str, str]]]:
    """The findings beyond the baseline, and the entries (with their count) that no finding uses."""
    left = Counter(baseline)
    new = []
    for finding in found:
        if left[finding.key] > 0:
            left[finding.key] -= 1
        else:
            new.append(finding)
    return new, +left


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("linter", choices=sorted(LINTERS))
    parser.add_argument("--root", type=Path, default=Path(__file__).resolve().parent.parent)
    change = parser.add_mutually_exclusive_group()
    change.add_argument("--prune", action="store_true")
    change.add_argument("--rewrite", action="store_true")
    args = parser.parse_args(argv)
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")  # type: ignore[union-attr]
    root = args.root.resolve()
    path = root / "ci" / f"{args.linter}_baseline.jsonl"
    found, baseline = LINTERS[args.linter](root), load(path)
    if args.rewrite:
        baseline = Counter(finding.key for finding in found)
        save(path, baseline)
    new, fixed = compare(found, baseline)
    if args.prune and fixed:
        baseline -= fixed
        save(path, baseline)
        fixed = Counter()
    for finding in new:
        print(f"FAIL {finding.path}:{finding.line}: {finding.rule} {finding.message}")
    for (rule, name, text), count in sorted(fixed.items()):
        print(f"FAIL {name}: {rule} is fixed ({count} times) but still in the baseline: {text[:100]}")
    if fixed:
        print(f"remove the fixed entries: python ci/lint_baseline.py {args.linter} --prune")
    print(f"{args.linter}: {len(found)} findings, {baseline.total()} in the baseline, {len(new)} new, "
          f"{fixed.total()} fixed")
    return 1 if new or fixed else 0


if __name__ == "__main__":
    sys.exit(main())
