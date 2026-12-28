#!/usr/bin/env bash
# Job "shellcheck": shellcheck on the tracked shell scripts with the rules of .shellcheckrc, in the version of ci/requirements-lint.txt.
# A finding that ci/shellcheck_baseline.jsonl does not hold fails the job, and so does an entry whose finding is fixed.
# shellcheck source=lib.sh
source "$(dirname "$0")/lib.sh"

venv="$WORK/shellcheck-venv"
rm -rf "$venv"
"$PYTHON" -m venv "$venv"
if [ -x "$venv/Scripts/python.exe" ]; then lint_python="$venv/Scripts/python.exe"; else lint_python="$venv/bin/python"; fi
status=0
"$lint_python" -m pip install -q -r "$(native "$ROOT/ci/requirements-lint.txt")" || status=$?
expect "pip install of the linters exit status" "$status" 0

status=0
"$lint_python" "$(native "$ROOT/ci/lint_baseline.py")" shellcheck > "$WORK/shellcheck.txt" 2>&1 || status=$?
cat "$WORK/shellcheck.txt"
expect "shellcheck against its baseline exit status" "$status" 0

finish
