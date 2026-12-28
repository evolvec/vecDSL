#!/usr/bin/env python3
"""The status checks main requires (D37): every job of the repository's workflows that runs on pull_request, with its
GitHub check name ("lint (3.11)" for a matrix job), minus the jobs listed in required-checks-exclude.txt.

    python .github/governance/required_checks.py                 # one check name per line
    python .github/governance/required_checks.py --payload       # the body of PUT .../branches/main/protection
    python .github/governance/required_checks.py --check FILE    # exit 1 when FILE (a payload) lists other checks

The payload is built from the workflows each time protect_main.sh runs, so a new CI job becomes required by running it
again after the job is merged (docs/PROCESS.md 4). PyYAML is used when present; without it a small reader handles the
subset of YAML the workflows use (job ids, name, if, strategy.matrix lists, on).
"""
from __future__ import annotations

import argparse
import itertools
import json
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parent.parent
EXCLUDE = HERE / "required-checks-exclude.txt"


def _load_yaml(text: str):
    try:
        import yaml  # type: ignore
    except ImportError:
        return _mini_yaml(text)
    return yaml.safe_load(text)


def _mini_yaml(text: str):
    """Enough of YAML for workflow headers: top-level `on`, jobs.<id>.{name,if,strategy.matrix.<k>: [..]}."""
    doc: dict = {"jobs": {}}
    on: object = None
    lines = text.splitlines()
    job = None
    in_jobs = False
    in_on = False
    matrix_indent = None
    for raw in lines:
        if not raw.strip() or raw.lstrip().startswith("#"):
            continue
        indent = len(raw) - len(raw.lstrip(" "))
        line = raw.strip()
        if indent == 0:
            in_jobs = line.startswith("jobs:")
            in_on = line.startswith("on:")
            if in_on:
                rest = line[3:].strip()
                on = {} if not rest else rest
            job = None
            continue
        if indent == 2 and in_on and isinstance(on, dict):
            key = line.split(":", 1)[0].strip()
            on[key] = None
            continue
        if in_jobs and indent == 2 and line.endswith(":"):
            job = line[:-1]
            doc["jobs"][job] = {}
            matrix_indent = None
            continue
        if in_jobs and job and indent == 4:
            matrix_indent = None
            m = re.match(r"(name|if):\s*(.+)$", line)
            if m:
                value = m.group(2).strip()
                # a name may be quoted; an `if` keeps its quotes, they are part of the expression
                doc["jobs"][job][m.group(1)] = value.strip("'\"") if m.group(1) == "name" else value
            continue
        if in_jobs and job and line == "matrix:":
            matrix_indent = indent
            doc["jobs"][job].setdefault("strategy", {})["matrix"] = {}
            continue
        if in_jobs and job and matrix_indent is not None and indent == matrix_indent + 2:
            m = re.match(r"([\w-]+):\s*\[(.*)\]\s*$", line)
            if m:
                vals = [v.strip().strip("'\"") for v in m.group(2).split(",") if v.strip()]
                doc["jobs"][job]["strategy"]["matrix"][m.group(1)] = vals
    doc["on"] = on
    return doc


def workflow_checks(path: Path) -> list[str]:
    d = _load_yaml(path.read_text(encoding="utf-8"))
    on = d.get("on", d.get(True))
    triggers = set(on) if isinstance(on, (dict, list)) else ({on} if isinstance(on, str) else set())
    if "pull_request" not in triggers:
        return []
    names = []
    for jid, j in (d.get("jobs") or {}).items():
        cond = str(j.get("if", ""))
        if re.search(r"github\.event_name\s*==\s*'push'|github\.event_name\s*!=\s*'pull_request'", cond):
            continue
        name = j.get("name", jid)
        matrix = (j.get("strategy") or {}).get("matrix")
        if isinstance(matrix, dict):
            keys = [k for k in matrix if k not in ("include", "exclude") and isinstance(matrix[k], list)]
            if keys:
                for combo in itertools.product(*[matrix[k] for k in keys]):
                    names.append(f"{name} ({', '.join(str(c) for c in combo)})")
                continue
            inc = matrix.get("include")
            if isinstance(inc, list) and inc and all(isinstance(x, dict) for x in inc):
                # an include-only matrix: GitHub names each job by the values of its entry (needs PyYAML)
                for x in inc:
                    names.append(f"{name} ({', '.join(str(v) for v in x.values())})")
                continue
        names.append(str(name))
    return names


def excluded() -> dict[str, str]:
    out = {}
    if EXCLUDE.is_file():
        for line in EXCLUDE.read_text(encoding="utf-8").splitlines():
            if line.strip() and not line.startswith("#"):
                name, _, why = line.partition(":")
                out[name.strip()] = why.strip()
    return out


def required(repo: Path = REPO) -> list[str]:
    ex = excluded()
    names: list[str] = []
    for wf in sorted((repo / ".github" / "workflows").glob("*.yml")):
        names += workflow_checks(wf)
    dup = sorted({n for n in names if names.count(n) > 1})
    if dup:
        # GitHub cannot tell two checks of one name apart: a required name would be satisfied by either of them
        raise ValueError(f"two workflow jobs produce the same check name: {', '.join(dup)} (rename one with name:)")
    return [n for n in names if n not in ex]


def payload(checks: list[str]) -> dict:
    # D37: single maintainer, so a pull request is required with 0 approvals (GitHub does not let an author approve
    # their own pull request); everything else is enforced for administrators too.
    return {
        # GitHub answers 422 when the deprecated list `contexts` stands beside `checks`.
        "required_status_checks": {"strict": True, "checks": [{"context": c} for c in checks]},
        "enforce_admins": True,
        "required_pull_request_reviews": {
            "dismiss_stale_reviews": True,
            "require_code_owner_reviews": False,
            "required_approving_review_count": 0,
            "require_last_push_approval": False,
        },
        "restrictions": None,
        "required_linear_history": True,
        "allow_force_pushes": False,
        "allow_deletions": False,
        "block_creations": False,
        "required_conversation_resolution": True,
        "lock_branch": False,
        "allow_fork_syncing": False,
    }


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", type=Path, default=REPO)
    ap.add_argument("--payload", action="store_true")
    ap.add_argument("--check", type=Path, default=None, help="a payload file to compare with the workflows")
    a = ap.parse_args(argv)
    try:
        checks = required(a.repo)
    except ValueError as e:
        print(f"required_checks: {e}", file=sys.stderr)
        return 1
    if a.check:
        rsc = json.loads(a.check.read_text(encoding="utf-8"))["required_status_checks"]
        have = [c["context"] for c in rsc["checks"]]
        if "contexts" in rsc:
            print("the payload holds contexts beside checks, which GitHub refuses")
            return 1
        missing, extra = sorted(set(checks) - set(have)), sorted(set(have) - set(checks))
        for m in missing:
            print(f"not required yet: {m}")
        for e in extra:
            print(f"required but no workflow job produces it: {e}")
        print(f"required checks: {len(have)} in {a.check.name}, {len(checks)} from the workflows")
        return 1 if missing or extra else 0
    if a.payload:
        sys.stdout.write(json.dumps(payload(checks), indent=2) + "\n")
    else:
        sys.stdout.write("\n".join(checks) + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
