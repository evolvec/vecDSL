#!/usr/bin/env bash
# Job "builders": the generated builders (vdbc/BUILDERS.md). Installs the VDBC core, the DuckDB driver and
# builders/python[dev] into a fresh virtual environment, checks that the generated files and the 28 examples are
# current, runs the builder TCK (builders/tests: generator, round trip, typing, prepare equality, DuckDB execute) and
# compiles the TypeScript and Java spikes. Needs vecdsl-cli/target/vecdsl-cli.jar from the job build-cli (or
# VECDSL_CLI_JAR), Node 22 with npm (the spike installs TypeScript 5.9.3) and a JDK 21.
# shellcheck source=lib.sh
source "$(dirname "$0")/lib.sh"

venv="$WORK/builders-venv"
rm -rf "$venv"
"$PYTHON" -m venv "$venv"
if [ -x "$venv/Scripts/python.exe" ]; then bpython="$venv/Scripts/python.exe"; else bpython="$venv/bin/python"; fi
status=0
"$bpython" -m pip install -q -e "$(native "$ROOT/vdbc-python/core")" -e "$(native "$ROOT/vdbc-python/drivers/duckdb")" \
	-e "$(native "$ROOT/builders/python")[dev]" || status=$?
expect "pip install -e core, duckdb driver, builders/python[dev] exit status" "$status" 0

export VECDSL_CLI_JAR="${VECDSL_CLI_JAR:-$(native "$ROOT/vecdsl-cli/target/vecdsl-cli.jar")}"
status=0
generated=$("$bpython" "$(native "$ROOT/builders/generator/run.py")" all --check 2>&1) || status=$?
expect "builders generator --check exit status" "$status" 0
expect "builders generator coverage" "$(grep -o '\$defs covered: [0-9]* of [0-9]*; gaps: [0-9]*' <<< "$generated")" \
	"\$defs covered: $BUILDER_DEFS; gaps: 0"
expect "builders generator per host" "$(grep -o '^per host: .*' <<< "$generated")" "per host: $BUILDER_HOSTS"

status=0
"$bpython" "$(native "$ROOT/builders/tests/regen_examples.py")" --check || status=$?
expect "builders examples (regen_examples.py --check) exit status" "$status" 0

status=0
summary=$(cd "$ROOT/builders/tests" && "$bpython" -m pytest -q -p no:cacheprovider 2>&1 | tail -n 1) || status=$?
expect "builders pytest exit status" "$status" 0
expect "builders pytest" "$(grep -o '^[0-9]* passed[^ ]*' <<< "$summary" | tr -d ',')" "$BUILDER_TESTS passed"

status=0
spikes=$(bash "$ROOT/builders/spikes/check.sh" 2>&1) || status=$?
printf '%s\n' "$spikes" > "$WORK/builders-spikes.txt"
expect "builders spikes (tsc --strict, javac 21) exit status" "$status" 0
expect "builders spikes" "$(tail -n 1 <<< "$spikes")" "spikes: all compiled and every negative case rejected"

# The TypeScript builder @vecdsl/builder and the Java builder: each check.sh builds the package and runs
# its builder TCK against the toolchain (VECDSL_CLI_JAR above).
# Its prepare equality runs against the TypeScript core, built here first.
status=0
(cd "$ROOT/vdbc-typescript/core" && npm ci --no-audit --no-fund --silent && npm run --silent build) || status=$?
expect "vdbc-typescript/core build (for the builder's prepare equality) exit status" "$status" 0
status=0
typescript=$(bash "$ROOT/builders/typescript/check.sh" 2>&1) || status=$?
printf '%s\n' "$typescript" > "$WORK/builders-typescript.txt"
expect "builders typescript (npm ci, tsc --strict, TCK, npm pack) exit status" "$status" 0
expect "builders typescript TCK" "$(grep -o '^builder TCK (typescript): [0-9]* passed.*' <<< "$typescript")" \
	"builder TCK (typescript): $BUILDER_TS_TCK"

# The Java core's jar first, so that the Java builder TCK runs prepare equality.
status=0
bash "$ROOT/vdbc-java/core/check.sh" --no-tests > "$WORK/builders-java-core.txt" 2>&1 || status=$?
expect "vdbc-java/core/check.sh --no-tests exit status" "$status" 0

status=0
java=$(bash "$ROOT/builders/java/check.sh" 2>&1) || status=$?
printf '%s\n' "$java" > "$WORK/builders-java.txt"
expect "builders java (javac --release 21, TCK) exit status" "$status" 0
expect "builders java TCK" "$(grep -o '^builder TCK (java): [0-9]* passed.*' <<< "$java")" \
	"builder TCK (java): $BUILDER_JAVA_TCK"

finish
