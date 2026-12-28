#!/usr/bin/env bash
# Job "embedded": vecDSL embedded in host code. The TypeScript tag @vecdsl/tag (vdbc-typescript/tag): npm ci
# and tsc of the core and of @vecdsl/driver-duckdb (for the tag's DuckDB case), then npm ci, tsc --strict of the package
# and the tests, the unit tests with node:test against the toolchain (the position rules against the parser's golden
# file, the rewriting, VL001 and VL004, the core at level Core, the tagged tutorial on DuckDB against the TCK's
# recording), npm pack (not published). The Java helper (vdbc-java/embedded): the core's jar, vecdsl-driver-duckdb with
# its SDK jars from Maven Central by SHA-256 (for the helper's DuckDB case), and check.sh (javac --release 21
# -Xlint:all -Werror, the jar, the tutorial at level Core, the unit tests). Needs Node 22.13 or later with npm, a JDK 21,
# Maven, Python 3, the jar of build-cli (or VECDSL_CLI_JAR), and network access to the npm registry, Maven Central and
# extensions.duckdb.org (DuckDB INSTALLs vss and fts once; VECDSL_DUCKDB_EXTENSIONS names a folder that holds them).
# shellcheck source=lib.sh
source "$(dirname "$0")/lib.sh"

export VECDSL_CLI_JAR="${VECDSL_CLI_JAR:-$(native "$ROOT/vecdsl-cli/target/vecdsl-cli.jar")}"
export MSYS_NO_PATHCONV=1
core="$ROOT/vdbc-typescript/core"
duckdb="$ROOT/vdbc-typescript/drivers/duckdb"
tag="$ROOT/vdbc-typescript/tag"

expect "node version 22 or later" "$(node -p 'Number(process.versions.node.split(".")[0]) >= 22')" "true"

status=0
(cd "$core" && npm ci --no-audit --no-fund --silent && node node_modules/typescript/bin/tsc -p tsconfig.json) || status=$?
expect "embedded: core npm ci and tsc exit status" "$status" 0
status=0
(cd "$duckdb" && npm ci --no-audit --no-fund --silent && node ../tools/build_runtime.mjs > /dev/null &&
	node node_modules/typescript/bin/tsc -p tsconfig.json) || status=$?
expect "embedded: @vecdsl/driver-duckdb npm ci and build exit status" "$status" 0

status=0
(cd "$tag" && npm ci --no-audit --no-fund --silent) || status=$?
expect "@vecdsl/tag npm ci exit status" "$status" 0
status=0
(cd "$tag" && node node_modules/typescript/bin/tsc -p tsconfig.json && node node_modules/typescript/bin/tsc -p tsconfig.test.json) ||
	status=$?
expect "@vecdsl/tag tsc --strict (package, tests) exit status" "$status" 0
status=0
(cd "$tag" && node --test --test-reporter=tap "build/test/**/*.test.js" > "$WORK/embedded-tag-tests.tap" 2>&1) || status=$?
expect "@vecdsl/tag unit tests exit status" "$status" 0
pass=$(sed -n 's/^# pass \([0-9]*\)$/\1/p' "$WORK/embedded-tag-tests.tap" | tail -n 1)
fail=$(sed -n 's/^# fail \([0-9]*\)$/\1/p' "$WORK/embedded-tag-tests.tap" | tail -n 1)
skipped=$(sed -n 's/^# skipped \([0-9]*\)$/\1/p' "$WORK/embedded-tag-tests.tap" | tail -n 1)
expect "@vecdsl/tag unit tests (passed/failed/skipped)" "${pass:-0}/${fail:-?}/${skipped:-0}" "$TAG_TESTS"
status=0
packed=$(cd "$tag" && mkdir -p build && npm pack --pack-destination build --silent 2>/dev/null | tail -n 1) || status=$?
expect "@vecdsl/tag npm pack exit status" "$status" 0
expect "@vecdsl/tag npm pack files" "$(tar tzf "$tag/build/$packed" | wc -l | tr -d ' ')" "$TAG_PACK_FILES"

# the Java helper: the core's jar, then vecdsl-driver-duckdb with the SDK jars of its jars.sha256
status=0
bash "$ROOT/vdbc-java/core/check.sh" --no-tests > "$WORK/embedded-java-core.txt" 2>&1 || status=$?
expect "embedded: vdbc-java/core/check.sh --no-tests exit status" "$status" 0
jars="$ROOT/vdbc-java/drivers/target/jars"
mkdir -p "$jars"
export VECDSL_JAVA_JARS="$(native "$jars")"
for coordinates in org.duckdb:duckdb_jdbc:2.0.0.1 com.google.code.gson:gson:2.13.2 \
	com.google.errorprone:error_prone_annotations:2.41.0; do
	name="$(cut -d: -f2 <<< "$coordinates")-$(cut -d: -f3 <<< "$coordinates").jar"
	[ -f "$jars/$name" ] && continue
	status=0
	mvn -q -B dependency:copy -Dartifact="$coordinates" -DoutputDirectory="$(native "$jars")" \
		> "$WORK/embedded-mvn.txt" 2>&1 || status=$?
	expect "mvn dependency:copy $coordinates exit status" "$status" 0
done
status=0
bash "$ROOT/vdbc-java/drivers/check.sh" --no-tests duckdb > "$WORK/embedded-java-driver.txt" 2>&1 || status=$?
expect "embedded: vdbc-java/drivers/check.sh --no-tests duckdb exit status" "$status" 0
status=0
check=$(bash "$ROOT/vdbc-java/embedded/check.sh" 2>&1) || status=$?
printf '%s\n' "$check" > "$WORK/embedded-java.txt"
expect "vdbc-java/embedded/check.sh exit status" "$status" 0
expect "java embedded tutorial" "$(grep -o '^3. tutorial: .*' <<< "$check")" \
	"3. tutorial: 3 statements read parameters, then VC005 (level VDBC Core)"
expect "java embedded unit tests" "$(grep -o '^unit tests (java embedded): [0-9]* passed, [0-9]* failed, [0-9]* skipped' <<< "$check")" \
	"unit tests (java embedded): $JAVA_EMBEDDED_TESTS"

finish
