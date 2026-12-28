#!/usr/bin/env python3
"""The TCK secret check: no recording under vdbc-tck/expected holds the value of a
secret variable of this environment or the fixed MinIO test secret, because the recordings are published.

The values come from the environment only: every variable whose name is a credential (PASSWORD, PWD, TOKEN, API_KEY,
SECRET, ACCESS_KEY, CREDENTIAL) and, always, the fixed MinIO test secret (the value of the Milvus extfs variables in
the compose file). Each value is searched as written and as JSON writes it inside a string. A value
shorter than MIN_LENGTH characters is not searched (it would match ordinary text) and is counted as skipped.
Nothing is printed but file names and counts: no value and no variable name.

Usage (repository root): python ci/tck_secrets.py [--root DIR] [--folder vdbc-tck/expected]
Exit status 0 when no file holds a value, 1 otherwise.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
from pathlib import Path

SECRET_NAME = re.compile(r"PASSWORD|PWD|TOKEN|API_KEY|SECRET|ACCESS_KEY|CREDENTIAL", re.I)
FIXED_TEST_SECRETS = ("minioadmin",)  # the MinIO keys of the Milvus compose file
MIN_LENGTH = 6


def secret_values(environ: dict[str, str]) -> tuple[list[str], int]:
    """(the values to search, the number of values too short to search)."""
    values = set(FIXED_TEST_SECRETS)
    short = 0
    for name, value in environ.items():
        if not SECRET_NAME.search(name) or not value:
            continue
        if len(value) < MIN_LENGTH:
            short += 1
            continue
        values.add(value)
    return sorted(values), short


def forms(value: str) -> set[bytes]:
    return {value.encode("utf-8"), json.dumps(value)[1:-1].encode("utf-8")}


def scan(folder: Path, values: list[str]) -> list[tuple[str, int]]:
    """(file, occurrences) for every file that holds one of the values."""
    patterns = [form for value in values for form in forms(value)]
    found = []
    for path in sorted(p for p in folder.rglob("*") if p.is_file()):
        data = path.read_bytes()
        count = sum(data.count(form) for form in set(patterns))
        if count:
            found.append((path.relative_to(folder).as_posix(), count))
    return found


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--root", type=Path, default=Path(__file__).resolve().parent.parent)
    parser.add_argument("--folder", default="vdbc-tck/expected")
    args = parser.parse_args(argv)
    folder = args.root / args.folder
    if not folder.is_dir():
        print(f"tck secret check: {folder.as_posix()} is missing")
        return 2
    values, short = secret_values(dict(os.environ))
    files = sum(1 for p in folder.rglob("*") if p.is_file())
    found = scan(folder, values)
    for name, count in found:
        print(f"FAIL {args.folder}/{name}: {count} occurrences of a secret value")
    print(f"tck secret check: {files} files, {len(values)} values searched ({len(FIXED_TEST_SECRETS)} fixed test secret), "
          f"{short} too short to search, {len(found)} files hold a value")
    return 1 if found else 0


if __name__ == "__main__":
    sys.exit(main())
