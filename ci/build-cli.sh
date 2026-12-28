#!/usr/bin/env bash
# Job "build-cli": vecdsl-cli with Maven (vecdsl-cli/BUILD.md, step 2): compiles the runtime bundle with the CLI, runs
# the JUnit tests (surefire), writes vecdsl-cli/target/vecdsl-cli.jar; then the smoke test of BUILD.md, step 4, and the
# quick checks of the serve process (tools/serve_client.py --quick) against the jar, or the command in VECDSL.
# shellcheck source=lib.sh
source "$(dirname "$0")/lib.sh"

status=0
(cd "$ROOT/vecdsl-cli" && timeout 1800 mvn -B -q clean package) || status=$?
expect "mvn clean package exit status" "$status" 0
reports=$("$PYTHON" -I "$ROOT/ci/junit_counts.py" "$ROOT/vecdsl-cli/target/surefire-reports" || true)
expect "surefire test runs" "$(head -n 1 <<< "$reports")" "$CLI_TESTS"
expect "surefire failures" "$(sed -n 2p <<< "$reports")" "failures 0 errors 0 skipped 0"

status=0
version=$(vecdsl version 2>&1) || status=$?
expect "vecdsl version exit status" "$status" 0
expect "vecdsl version" "$(grep -c '^vecdsl-cli: ' <<< "$version")" 1
status=0
negative=$(vecdsl check "$ROOT/spec/negative/wf_recall_one.vecDSL" 2>&1) || status=$?
expect "check of spec/negative/wf_recall_one.vecDSL (exit, summary)" "$status $(tail -n 1 <<< "$negative" | tr -d '\r')" \
	"1 1 program, 1 error, 0 warnings"

status=0
client=(--quick --workspace "$(native "$ROOT")" --out "$(native "$WORK/serve-quick")")
if [ -n "${VECDSL:-}" ]; then
	client+=(--command "$VECDSL")
else
	client+=(--jar "$(native "$ROOT/vecdsl-cli/target/vecdsl-cli.jar")")
fi
quick=$("$PYTHON" -I "$(native "$ROOT/vecdsl-cli/tools/serve_client.py")" "${client[@]}" 2>&1) || status=$?
printf '%s\n' "$quick" > "$WORK/serve-quick.txt"
expect "serve_client.py --quick exit status" "$status" 0
expect "serve_client.py --quick" "$(tail -n 1 <<< "$quick" | tr -d '\r' | grep -o '[0-9]* of [0-9]* checks passed')" \
	"$SERVE_QUICK_SUMMARY"

finish
