#!/usr/bin/env python3
"""The workflow check: no real secret reaches code from a fork.

Rules, each a failure with the workflow, the job and the line:
  W1  `pull_request_target` never checks out fork code: no actions/checkout step whose `ref:` names the pull
      request's head (github.event.pull_request.head.*, github.head_ref, refs/pull/...) and no `git fetch` or
      `git checkout` of such a ref in a run step.
  W2  a secret (`${{ secrets.NAME }}`, GITHUB_TOKEN excepted) appears only in a workflow whose triggers are all
      manual or scheduled (workflow_dispatch, schedule), in a job that runs in a protected environment
      (`environment:`) and only on main (`if:` naming refs/heads/main); never in a workflow-level env.
  W3  `pull_request_target` and `workflow_run` workflows use no secret at all (they run with the base repository's
      secrets for events a fork can cause).
  W4  a credential written as a plain value (an env key with PASSWORD, TOKEN, API_KEY, SECRET or ACCESS_KEY in its
      name) is a fixed test value of a local service and must be listed in the "Test-only credentials" table of
      ci/README.md (plain workflow variables, documented as test-only, not secrets).
The workflows are read line by line (standard library only, no YAML package): the checks need the trigger block, the
job blocks by indentation, `environment:`, `if:`, `uses:`, `with:` and `env:` keys, which GitHub's YAML writes in
block style in this repository; a flow-style job (`jobs: {a: ...}`) is refused as unreadable.

Usage (repository root): python ci/workflow_check.py [--root DIR] [WORKFLOW ...]
Exit status 0 when every workflow passes, 1 otherwise.
"""
from __future__ import annotations

import argparse
import re
import sys
from dataclasses import dataclass, field
from pathlib import Path

SECRET = re.compile(r"\$\{\{\s*secrets\.([A-Za-z_][A-Za-z0-9_]*)")
FORK_REF = re.compile(r"github\.event\.pull_request\.head\.|github\.head_ref|refs/pull/|pull/\$\{\{")
CREDENTIAL = re.compile(r"PASSWORD|TOKEN|API_KEY|SECRET|ACCESS_KEY", re.I)
MANUAL = {"workflow_dispatch", "schedule"}
README_TABLE = "Test-only credentials"


@dataclass
class Job:
    name: str
    start: int
    end: int = 0
    environment: str = ""
    condition: str = ""
    secrets: list[tuple[int, str]] = field(default_factory=list)


def indent(line: str) -> int:
    return len(line) - len(line.lstrip(" "))


def triggers(lines: list[str]) -> list[str]:
    for number, line in enumerate(lines):
        match = re.match(r'^(?:on|"on"|\'on\'|true):\s*(.*)$', line)
        if not match:
            continue
        rest = match.group(1).split("#", 1)[0].strip()
        if rest.startswith("["):
            return [t.strip() for t in rest.strip("[]").split(",") if t.strip()]
        if rest:
            return [rest]
        found = []
        for after in lines[number + 1:]:
            if after.strip() == "" or after.lstrip().startswith("#"):
                continue
            if indent(after) == 0:
                break
            if indent(after) == 2 and re.match(r"^  [A-Za-z_]+:", after):
                found.append(after.strip().split(":", 1)[0])
        return found
    return []


def jobs_of(lines: list[str]) -> tuple[list[Job], int | None]:
    """The jobs by their line ranges, and the line of the `jobs:` key."""
    start = next((i for i, line in enumerate(lines) if re.match(r"^jobs:\s*$", line)), None)
    if start is None:
        return [], None
    jobs: list[Job] = []
    for i in range(start + 1, len(lines)):
        line = lines[i]
        if line.strip() == "" or line.lstrip().startswith("#"):
            continue
        if indent(line) == 0:
            break
        match = re.match(r"^  ([A-Za-z0-9_-]+):\s*$", line)
        if match:
            if jobs:
                jobs[-1].end = i
            jobs.append(Job(match.group(1), i))
    if jobs:
        jobs[-1].end = next((i for i in range(jobs[-1].start + 1, len(lines))
                             if lines[i].strip() and not lines[i].lstrip().startswith("#") and indent(lines[i]) == 0),
                            len(lines))
    for job in jobs:
        for i in range(job.start + 1, job.end):
            line = lines[i]
            if indent(line) == 4 and line.strip().startswith("environment:"):
                value = line.split(":", 1)[1].strip()
                if not value:  # environment: {name: x} in block style
                    value = next((lines[j].split(":", 1)[1].strip() for j in range(i + 1, job.end)
                                  if indent(lines[j]) == 6 and lines[j].strip().startswith("name:")), "")
                job.environment = value.strip("'\"")
            if indent(line) == 4 and line.strip().startswith("if:"):
                job.condition = line.split(":", 1)[1].strip()
            for match in SECRET.finditer(line):
                job.secrets.append((i + 1, match.group(1)))
    return jobs, start


def checkout_refs(lines: list[str], job: Job) -> list[tuple[int, str]]:
    """(line, ref) of every actions/checkout step's `ref:` and every git fetch or checkout of a pull request ref."""
    found = []
    for i in range(job.start + 1, job.end):
        line = lines[i]
        if re.search(r"uses:\s*actions/checkout@", line):
            step = indent(line) - 2 if line.lstrip().startswith("- ") else indent(line)
            for j in range(i + 1, job.end):
                nxt = lines[j]
                if nxt.strip() and indent(nxt) <= step:
                    break
                if nxt.strip().startswith("ref:"):
                    found.append((j + 1, nxt.split(":", 1)[1].strip()))
        if re.search(r"\bgit\s+(fetch|checkout|switch)\b", line) and FORK_REF.search(line):
            found.append((i + 1, line.strip()))
    return found


def documented(root: Path) -> set[str]:
    """The values of the "Test-only credentials" table of ci/README.md (its second column, in backticks)."""
    path = root / "ci" / "README.md"
    if not path.is_file():
        return set()
    values: set[str] = set()
    inside = False
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.startswith("#"):
            inside = README_TABLE in line
            continue
        if inside and line.startswith("|"):
            cells = [c.strip() for c in line.strip("|").split("|")]
            if len(cells) >= 2:
                values.update(re.findall(r"`([^`]+)`", cells[1]))
    return values


def check(path: Path, root: Path) -> list[str]:
    text = path.read_text(encoding="utf-8")
    lines = text.splitlines()
    name = path.relative_to(root).as_posix() if path.is_relative_to(root) else path.as_posix()
    problems: list[str] = []
    events = triggers(lines)
    jobs, jobs_line = jobs_of(lines)
    if re.search(r"^jobs:\s*\{", text, re.M):
        problems.append(f"{name}: jobs in flow style cannot be read by this check")
    fork_events = {"pull_request_target", "workflow_run"} & set(events)
    for job in jobs:
        if "pull_request_target" in events:
            for number, ref in checkout_refs(lines, job):
                if FORK_REF.search(ref):
                    problems.append(f"{name}:{number}: W1 job {job.name}: pull_request_target checks out fork code ({ref})")
        for number, secret in job.secrets:
            if secret == "GITHUB_TOKEN":
                continue
            if fork_events:
                problems.append(f"{name}:{number}: W3 job {job.name}: secret {secret} in a {'/'.join(sorted(fork_events))} workflow")
                continue
            reasons = []
            if not set(events) or not set(events) <= MANUAL:
                reasons.append(f"triggers {', '.join(events) or 'none'} (only workflow_dispatch or schedule)")
            if not job.environment:
                reasons.append("no protected environment (environment:)")
            if "refs/heads/main" not in job.condition:
                reasons.append("not restricted to main (if: github.ref == 'refs/heads/main')")
            if reasons:
                problems.append(f"{name}:{number}: W2 job {job.name}: secret {secret}: {'; '.join(reasons)}")
    top = len(lines) if jobs_line is None else jobs_line
    for i in range(top):
        for match in SECRET.finditer(lines[i]):
            if match.group(1) != "GITHUB_TOKEN":
                problems.append(f"{name}:{i + 1}: W2 secret {match.group(1)} outside a job (workflow-level env)")
    known = documented(root)
    for i, line in enumerate(lines):
        entry = re.match(r"^\s+([A-Za-z_][A-Za-z0-9_]*):\s*(.+?)\s*$", line)
        if not entry or not CREDENTIAL.search(entry.group(1)):
            continue
        value = entry.group(2).split(" #", 1)[0].strip().strip("'\"")
        if "${{" in value or value in ("", "|", ">", ">-") or value.startswith("$"):
            continue
        if value not in known:
            problems.append(f"{name}:{i + 1}: W4 {entry.group(1)} is a plain credential that ci/README.md's "
                            f"\"{README_TABLE}\" table does not list as a test-only value")
    return problems


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--root", type=Path, default=Path(__file__).resolve().parent.parent)
    parser.add_argument("workflows", nargs="*", type=Path)
    args = parser.parse_args(argv)
    files = args.workflows or sorted((args.root / ".github" / "workflows").glob("*.y*ml"))
    problems = [p for path in files for p in check(path, args.root)]
    for problem in problems:
        print(f"FAIL {problem}")
    print(f"workflow check: {len(files)} workflows, {len(problems)} problems")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
