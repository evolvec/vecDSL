#!/usr/bin/env bash
# Job "ruff": ruff on the tracked Python files with the rules of ruff.toml, in the version of ci/requirements-lint.txt.
# A finding that ci/ruff_baseline.jsonl does not hold fails the job, and so does an entry whose finding is fixed.
# shellcheck source=lib.sh
source "$(dirname "$0")/lib.sh"

venv="$WORK/ruff-venv"
rm -rf "$venv"
"$PYTHON" -m venv "$venv"
if [ -x "$venv/Scripts/python.exe" ]; then lint_python="$venv/Scripts/python.exe"; else lint_python="$venv/bin/python"; fi
status=0
"$lint_python" -m pip install -q -r "$(native "$ROOT/ci/requirements-lint.txt")" || status=$?
expect "pip install of the linters exit status" "$status" 0

status=0
"$lint_python" "$(native "$ROOT/ci/test_lint_baseline.py")" > "$WORK/lint-baseline-tests.txt" 2>&1 || status=$?
tail -n 3 "$WORK/lint-baseline-tests.txt"
expect "test_lint_baseline.py exit status" "$status" 0

status=0
"$lint_python" "$(native "$ROOT/ci/lint_baseline.py")" ruff > "$WORK/ruff.txt" 2>&1 || status=$?
cat "$WORK/ruff.txt"
expect "ruff against its baseline exit status" "$status" 0

finish
