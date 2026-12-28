#!/usr/bin/env bash
# Job "lint": vecdsl-lint (vecdsl-lint/README.md): installs the package into a fresh virtual environment, runs its
# tests (pytest) and mypy --strict, checks that the shared fixtures are current, then lints the repository outside
# vecdsl-lint's own test material, which must be clean. Needs vecdsl-cli/target/vecdsl-cli.jar from the job build-cli
# (or VECDSL_CLI_JAR).
# shellcheck source=lib.sh
source "$(dirname "$0")/lib.sh"

venv="$WORK/lint-venv"
rm -rf "$venv"
"$PYTHON" -m venv "$venv"
if [ -x "$venv/Scripts/python.exe" ]; then lint_python="$venv/Scripts/python.exe"; else lint_python="$venv/bin/python"; fi
status=0
"$lint_python" -m pip install -q -e "$(native "$ROOT/vecdsl-lint")[test]" || status=$?
expect "pip install -e vecdsl-lint[test] exit status" "$status" 0

export VECDSL_CLI_JAR="${VECDSL_CLI_JAR:-$(native "$ROOT/vecdsl-cli/target/vecdsl-cli.jar")}"
status=0
summary=$(cd "$ROOT/vecdsl-lint" && "$lint_python" -m pytest -q -p no:cacheprovider 2>&1 | tail -n 1) || status=$?
expect "vecdsl-lint pytest exit status" "$status" 0
expect "vecdsl-lint pytest" "$(grep -o '[0-9]* passed' <<< "$summary")" "$LINT_TESTS passed"

status=0
(cd "$ROOT/vecdsl-lint" && "$lint_python" -m mypy --strict >/dev/null) || status=$?
expect "mypy --strict vecdsl-lint exit status" "$status" 0

status=0
"$lint_python" -I "$(native "$ROOT/vecdsl-lint/tests/tools/fixture_json.py")" --check || status=$?
expect "fixture_json.py --check exit status" "$status" 0

status=0
# The repository is linted as a fresh clone,
# and so CI, holds it. A clone holds the top-level folders that .gitignore lets in (its "!/<name>/" lines) and nothing
# else, so only those are scanned; a working tree also holds untracked folders at the top (old copies,
# virtual environments). Inside those folders vecdsl-lint skips by name (its defaults:
# node_modules, target, __pycache__, build, dist, out and others), and the git-ignored work folders that a working tree
# fills are skipped by name too: vdbc-tck/work (the TCK runs), ci/.work, org.ftn.vecDSL.tests/generated
# and samples/generated, Eclipse's bin and test-bin. No tracked host file has one of these names on its path, and a
# tracked fragment hidden by a skip would lower the count that LINT_REPO_SUMMARY checks.
lint_roots=()
while IFS= read -r name; do
	if [ -d "$ROOT/$name" ]; then lint_roots+=("$name"); fi
done < <(tr -d '\r' < "$ROOT/.gitignore" | sed -n 's|^!/\([^/*][^/]*\)/$|\1|p')
if [ "${#lint_roots[@]}" -eq 0 ]; then
	echo "lint.sh: .gitignore names no top-level folder in a !/<name>/ line" >&2
	exit 2
fi
lint_excludes=(--exclude fixtures --exclude examples --exclude .work --exclude work
	--exclude generated --exclude bin --exclude test-bin)
repo=$(cd "$ROOT" && "$lint_python" -m vecdsl_lint "${lint_roots[@]}" "${lint_excludes[@]}" \
	--sarif "$(native "$WORK/vecdsl-lint.sarif")" 2>&1) || status=$?
printf '%s\n' "$repo" > "$WORK/vecdsl-lint.txt"
expect "vecdsl-lint on the repository exit status" "$status" 0
expect "vecdsl-lint on the repository" "$(tail -n 1 <<< "$repo" | tr -d '\r' | grep -o '[0-9]* fragments, [0-9]* errors')" \
	"$LINT_REPO_SUMMARY"

finish
