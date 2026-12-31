#!/usr/bin/env python3
"""Repository checks of the governance workflow (D37). Runs in CI, where git is available.

    python .github/governance/repo_check.py hygiene
    python .github/governance/repo_check.py review-gate --base <sha> --head <sha> --body-file <file>
    python .github/governance/repo_check.py main-guard --event <GITHUB_EVENT_PATH>

hygiene      H1 no CR in a tracked path .gitattributes marks eol=lf; H2 no tracked file that the ignore rules ignore
             (a `git add -f`); H3 every `bash ci/<x>.sh` of a workflow exists and is tracked; H4 no ci script reads an
             ignored source path that its workflow job does not produce first (the untracked
             org.ftn.vecDSL.tests/generated); H5 every CODEOWNERS pattern matches a tracked path; H6 the
             protection payload builder lists exactly the workflow checks (required_checks.py); H7 the documents named
             in README.md, ARCHITECTURE.md, CONTRIBUTING.md and docs/internals/process.md exist.
review-gate  a pull request that changes a gated path (the SPI, the specification, the IR schema, the toolchain and
             adapter protocols, the grammar, the generators, CI and governance) carries the gate checklist of
             .github/pull_request_template.md with every box ticked and a `Reviewed-by:` line.
main-guard   a push to main is not forced, holds no merge commit, and every pushed commit was committed by GitHub
             (a pull request merged by rebase); otherwise the job fails and names the commits (the detective control
             where branch protection is not available, D37 path B).
"""
from __future__ import annotations

import argparse
import fnmatch
import json
import re
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parent.parent
sys.path.insert(0, str(HERE))
from govlib import GitIgnore, eol_kind, is_binary, lf_required  # noqa: E402
import required_checks  # noqa: E402

# Paths whose change needs the human review gate (D37, PROCESS.md 2). fnmatch patterns over repository paths.
GATED = [
    "vdbc/SPEC.md", "vdbc/DECISIONS.md", "vdbc/api/*", "vdbc/COMPATIBILITY.md",
    "spec/*", "org.ftn.vecDSL/src/org/ftn/vecDSL/VecDSL.xtext",
    "org.ftn.vecDSL/src/org/ftn/vecDSL/generator/*", "org.ftn.vecDSL/src/org/ftn/vecDSL/ir/*",
    "org.ftn.vecDSL/src/org/ftn/vecDSL/validation/*",
    "vdbc-tck/ADAPTER.md", "vdbc-tck/tcklib/compare.py", "vdbc-tck/expected/*",
    "vecdsl-cli/PROTOCOL.md", "vecdsl-cli/src/main/java/org/ftn/vecDSL/cli/*",
    "ci/expected.env", ".github/*", "CONTRIBUTING.md", "SECURITY.md", "docs/internals/releasing.md", "docs/internals/process.md",
]
GATE_HEADING = "## Review gate"
GITHUB_COMMITTER = "noreply@github.com"


def git(*args: str) -> str:
    return subprocess.run(["git", *args], cwd=REPO, check=True, stdout=subprocess.PIPE).stdout.decode("utf-8")


def tracked() -> list[str]:
    return [p for p in git("ls-files", "-z").split("\0") if p]


def gated(paths: list[str]) -> list[str]:
    return sorted(p for p in paths if any(fnmatch.fnmatch(p, g) for g in GATED))


# --- hygiene -------------------------------------------------------------------------------------------------------

def workflow_jobs(text: str) -> dict[str, list[str]]:
    """job id -> the lines of its block (enough for `run:` lines; no YAML needed)."""
    jobs: dict[str, list[str]] = {}
    cur = None
    in_jobs = False
    for line in text.splitlines():
        if re.match(r"^jobs:\s*$", line):
            in_jobs = True
            continue
        if in_jobs and re.match(r"^\S", line):
            in_jobs = False
        if in_jobs:
            m = re.match(r"^  ([A-Za-z0-9_-]+):\s*$", line)
            if m:
                cur = m.group(1)
                jobs[cur] = []
            elif cur:
                jobs[cur].append(line)
    return jobs


def hygiene() -> int:
    files = tracked()
    tset = set(files)
    attrs = (REPO / ".gitattributes").read_text(encoding="utf-8") if (REPO / ".gitattributes").is_file() else ""
    gi = GitIgnore.for_tree(REPO, exclude_file=REPO / ".git" / "info" / "exclude")
    problems: list[str] = []
    for p in files:
        if lf_required(p, attrs):
            data = (REPO / p).read_bytes() if (REPO / p).is_file() else b""
            if not is_binary(data) and eol_kind(data) not in ("lf", "none"):
                problems.append(f"H1 CR in an eol=lf file: {p}")
    for p in files:
        if gi.ignored(p):
            problems.append(f"H2 tracked but ignored (added with -f?): {p} ({gi.why(p)})")
    # H3, H4
    for wf in sorted((REPO / ".github" / "workflows").glob("*.yml")):
        jobs = workflow_jobs(wf.read_text(encoding="utf-8"))
        for jid, lines in jobs.items():
            body = "\n".join(lines)
            for m in re.finditer(r"\bbash\s+(ci/[\w./-]+\.sh)", body):
                if m.group(1) not in tset:
                    problems.append(f"H3 {wf.name} job {jid} runs {m.group(1)}, which is not tracked")
            for m in re.finditer(r"\bbash\s+(ci/[\w./-]+\.sh)", body):
                script = REPO / m.group(1)
                if not script.is_file():
                    continue
                text = script.read_text(encoding="utf-8", errors="replace")
                if "org.ftn.vecDSL.tests/generated" in re.sub(r"(?m)^\s*#.*$", "", text):
                    producers = ("gen-java-projects.sh", "ci/tests.sh", "path: org.ftn.vecDSL.tests/generated")
                    if not any(pr in body for pr in producers) and "gen-java-projects" not in text:
                        problems.append(f"H4 {wf.name} job {jid}: {m.group(1)} reads org.ftn.vecDSL.tests/generated "
                                        "(ignored, not in a checkout) and no step of the job writes it first")
    co = REPO / ".github" / "CODEOWNERS"
    if co.is_file():
        for n, line in enumerate(co.read_text(encoding="utf-8").splitlines(), 1):
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            pat = line.split()[0]
            rx = pat.lstrip("/")
            hit = any(fnmatch.fnmatch(p, rx.rstrip("/") + ("/*" if rx.endswith("/") else "")) or p == rx or
                      p.startswith(rx.rstrip("/") + "/") for p in files) if pat != "*" else True
            if not hit:
                problems.append(f"H5 CODEOWNERS:{n}: {pat} matches no tracked path")
    try:
        checks = required_checks.required(REPO)
    except ValueError as e:
        checks = []
        problems.append(f"H6 {e}")
    if not checks:
        problems.append("H6 no workflow job runs on pull_request: nothing to require")
    gov = workflow_jobs((REPO / ".github" / "workflows" / "governance.yml").read_text(encoding="utf-8")) \
        if (REPO / ".github" / "workflows" / "governance.yml").is_file() else {}
    for need in ("governance", "review-gate"):
        if gov and need not in checks:
            problems.append(f"H6 the governance job {need} is not among the required checks")
    for doc in ("README.md", "ARCHITECTURE.md", "CONTRIBUTING.md", "docs/internals/process.md"):
        p = REPO / doc
        if not p.is_file():
            continue
        for m in re.finditer(r"\]\((?!https?:|#|mailto:)([^)#\s]+)", p.read_text(encoding="utf-8")):
            target = (p.parent / m.group(1)).resolve()
            if not target.exists():
                problems.append(f"H7 {doc} links to {m.group(1)}, which does not exist")
    for pr in problems:
        print(pr)
    print(f"hygiene: {len(files)} tracked files, {len(checks)} required checks: {len(problems)} problem(s)")
    return 1 if problems else 0


# --- review gate ---------------------------------------------------------------------------------------------------

def gate_section(body: str) -> tuple[list[str], list[str], str]:
    """(unticked boxes, ticked boxes, reviewer) of the review-gate section of a pull request body."""
    body = body.replace("\r\n", "\n")
    i = body.find(GATE_HEADING)
    if i < 0:
        return [], [], ""
    sect = body[i + len(GATE_HEADING):]
    j = sect.find("\n## ")
    sect = sect[:j] if j >= 0 else sect
    unticked = re.findall(r"^\s*[-*] \[ \] (.+)$", sect, re.M)
    ticked = re.findall(r"^\s*[-*] \[[xX]\] (.+)$", sect, re.M)
    rv = re.search(r"^Reviewed-by:\s*(\S.*)$", sect, re.M)
    return unticked, ticked, rv.group(1).strip() if rv else ""


def review_gate(base: str, head: str, body: str) -> int:
    changed = [p for p in git("diff", "--name-only", "-z", f"{base}...{head}").split("\0") if p]
    g = gated(changed)
    if not g:
        print(f"review-gate: {len(changed)} changed file(s), none gated: no review gate needed")
        return 0
    print(f"review-gate: {len(g)} gated file(s) of {len(changed)}:")
    for p in g[:40]:
        print(f"  {p}")
    unticked, ticked, reviewer = gate_section(body)
    errs = []
    if not ticked and not unticked:
        errs.append(f"the pull request body has no '{GATE_HEADING}' section (copy it from the template)")
    for u in unticked:
        errs.append(f"unticked: {u.strip()}")
    if (ticked or unticked) and len(ticked) < 6:
        errs.append(f"{len(ticked)} ticked box(es); the gate has 6")
    if not reviewer:
        errs.append("no 'Reviewed-by:' line in the gate section")
    for e in errs:
        print(f"  GATE: {e}")
    print("review-gate: " + ("FAILED" if errs else f"passed, reviewed by {reviewer}"))
    return 1 if errs else 0


# --- main guard ----------------------------------------------------------------------------------------------------

def merged_pull_requests(repo: str, sha: str) -> int | None:
    """How many merged pull requests GitHub associates with the commit, or None when GitHub cannot be asked."""
    try:
        out = subprocess.run(["gh", "api", f"repos/{repo}/commits/{sha}/pulls", "--jq",
                              "[.[] | select(.merged_at != null)] | length"],
                             capture_output=True, text=True, check=True, timeout=60).stdout.strip()
        return int(out)
    except (OSError, subprocess.SubprocessError, ValueError):
        return None


def main_guard(event: dict, parents: dict[str, int], merged: dict[str, int | None] | None = None) -> int:
    """A commit on main came from a merged pull request: GitHub says so for the commit (a rebase merge rewrites the
    commits with the merging user as committer), or GitHub itself is the committer (a squash merge)."""
    errs = []
    merged = merged or {}
    if event.get("forced"):
        errs.append(f"forced push: {event.get('before', '')[:7]} was replaced by {event.get('after', '')[:7]}")
    for c in event.get("commits", []):
        sha = c.get("id", "")[:7]
        if parents.get(c.get("id", ""), 1) > 1:
            errs.append(f"{sha}: a merge commit (main keeps a linear history)")
        committer = (c.get("committer") or {}).get("email", "")
        if committer != GITHUB_COMMITTER and not merged.get(c.get("id", "")):
            errs.append(f"{sha}: pushed directly by {committer or 'unknown'}, not merged from a pull request")
    for e in errs:
        print(f"main-guard: {e}")
    print(f"main-guard: {len(event.get('commits', []))} commit(s): " + ("FAILED" if errs else "ok"))
    return 1 if errs else 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("hygiene")
    rg = sub.add_parser("review-gate")
    rg.add_argument("--base", required=True)
    rg.add_argument("--head", required=True)
    rg.add_argument("--body-file", type=Path, required=True)
    mg = sub.add_parser("main-guard")
    mg.add_argument("--event", type=Path, required=True)
    a = ap.parse_args(argv)
    if a.cmd == "hygiene":
        return hygiene()
    if a.cmd == "review-gate":
        return review_gate(a.base, a.head, a.body_file.read_text(encoding="utf-8") if a.body_file.is_file() else "")
    ev = json.loads(a.event.read_text(encoding="utf-8"))
    parents = {}
    merged = {}
    repo = (ev.get("repository") or {}).get("full_name", "")
    for c in ev.get("commits", []):
        try:
            parents[c["id"]] = len(git("rev-list", "--parents", "-n", "1", c["id"]).split()) - 1
        except subprocess.CalledProcessError:
            parents[c["id"]] = 1
        merged[c["id"]] = merged_pull_requests(repo, c["id"]) if repo else None
    return main_guard(ev, parents, merged)


if __name__ == "__main__":
    sys.exit(main())
