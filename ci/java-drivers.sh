#!/usr/bin/env bash
# Job "java-drivers": the Java DuckDB and LanceDB drivers of VDBC (vdbc-java/drivers), Tier 1 (SPEC 4): the
# SDK jars from Maven Central (mvn dependency:copy-dependencies of the generated programs' pom.xml) checked by name and
# SHA-256 against vdbc-java/drivers/<vendor>/jars.sha256, the shipped runtime against the generator
# (tools/sync_runtime.py --check, and --jar against vecdsl gen), check.sh (javac --release 21 -Xlint:all -Werror, the
# jars, the unit tests), and the TCK at level Execute for both vendors with the Java adapter through the unchanged
# runner. The old SDKs of T-VER-2 come from Maven Central too (mvn dependency:get). Needs
# vecdsl-cli/target/vecdsl-cli.jar from the job build-cli (or VECDSL_CLI_JAR), a JDK 21, Maven and Python 3.11 or
# later; DuckDB downloads its vss and fts extensions once (INSTALL) unless VECDSL_DUCKDB_EXTENSIONS names a folder.
# shellcheck source=lib.sh
source "$(dirname "$0")/lib.sh"

# lance-core 14.0.2 ships its JNI library for linux-x86-64,
# linux-aarch64 and darwin-aarch64 only, so the Java LanceDB driver cannot start on native Windows. In Git Bash the
# job runs DuckDB, reports LanceDB as skipped with the reason, and expects the DuckDB part of the counts; Linux (and
# Docker on Windows, docs/internals/platforms.md) stays the reference for LanceDB. ci/test_java_drivers_platform.sh tests the switch.
vendors=(duckdb lancedb)
case "$(uname -s)" in
MINGW* | MSYS* | CYGWIN*)
	vendors=(duckdb)
	echo "skip  Java LanceDB driver: unit tests and TCK Execute (lance-core ships no Windows library; run it in WSL2 or Docker)"
	;;
esac
want_tests=$JAVA_DRIVER_TESTS
[ "${#vendors[@]}" -eq 1 ] && want_tests=${JAVA_DRIVER_TESTS%% lancedb=*}
if [ -z "${JAVA_DRIVERS_PLATFORM_TEST:-}" ]; then
	status=0
	bash "$ROOT/ci/test_java_drivers_platform.sh" > "$WORK/java-drivers-platform-test.txt" 2>&1 || status=$?
	expect "ci/test_java_drivers_platform.sh (the platform switch on stubs) exit status" "$status" 0
fi

for vendor in "${vendors[@]}"; do
	[ -d "$ROOT/org.ftn.vecDSL.tests/generated/$vendor/java" ] ||
		{ echo "no generated Java project of $vendor: run bash ci/tests.sh (or ci/gen-java-projects.sh) first" >&2; exit 2; }
done
export VECDSL_CLI_JAR="${VECDSL_CLI_JAR:-$(native "$ROOT/vecdsl-cli/target/vecdsl-cli.jar")}"
jars="$ROOT/vdbc-java/drivers/target/jars"
mkdir -p "$jars"
export VECDSL_JAVA_JARS="$(native "$jars")"
for vendor in "${vendors[@]}"; do
	status=0
	(cd "$ROOT/org.ftn.vecDSL.tests/generated/$vendor/java" && mvn -q -B dependency:copy-dependencies \
		-DoutputDirectory="$(native "$jars")") > "$WORK/java-drivers-mvn-$vendor.txt" 2>&1 || status=$?
	expect "mvn dependency:copy-dependencies ($vendor) exit status" "$status" 0
done
for coordinates in org.duckdb:duckdb_jdbc:1.4.1.0 org.lance:lance-core:13.0.0; do
	status=0
	mvn -q -B dependency:get -Dtransitive=false -Dartifact="$coordinates" > "$WORK/java-drivers-old-sdk.txt" 2>&1 || status=$?
	expect "the old SDK of T-VER-2, $coordinates (mvn dependency:get) exit status" "$status" 0
done

status=0
sync=$(cd "$ROOT" && "$PYTHON" vdbc-java/drivers/tools/sync_runtime.py --check 2>&1) || status=$?
expect "sync_runtime.py --check exit status" "$status" 0
status=0
sync=$(cd "$ROOT" && "$PYTHON" vdbc-java/drivers/tools/sync_runtime.py --jar "$VECDSL_CLI_JAR" 2>&1) || status=$?
printf '%s\n' "$sync" > "$WORK/java-drivers-sync.txt"
expect "sync_runtime.py --jar exit status" "$status" 0

status=0
check=$(bash "$ROOT/vdbc-java/drivers/check.sh" "${vendors[@]}" 2>&1) || status=$?
printf '%s\n' "$check" > "$WORK/java-drivers-check.txt"
expect "vdbc-java/drivers/check.sh exit status" "$status" 0
tests=""
for vendor in "${vendors[@]}"; do
	tests="$tests${tests:+ }$vendor=$(grep -o "unit tests (java driver $vendor): [0-9]* passed, [0-9]* failed, [0-9]* skipped" <<< "$check" | head -n 1 | sed 's/.*: \([0-9]*\) passed, \([0-9]*\) failed, \([0-9]*\) skipped/\1\/\2\/\3/')"
done
expect "java driver unit tests (passed/failed/skipped)" "$tests" "$want_tests"

# the adapter as a java command (a "bash" word would find Windows' System32 bash.exe before Git's)
for vendor in "${vendors[@]}"; do
	classpath=$(cd "$ROOT" && bash vdbc-java/tck/adapter.sh "$vendor" --classpath | tail -n 1)
	if [ "$vendor" = duckdb ]; then url="vecdsl:duckdb::memory:"; else url="vecdsl:lancedb:$(native "$WORK/tck-lancedb")"; fi
	status=0
	tck=$(cd "$ROOT" && "$PYTHON" vdbc-tck/run_tck.py --host java \
		--adapter "java --add-opens=java.base/java.nio=ALL-UNNAMED -cp $classpath org.ftn.vecdsl.vdbc.tck.Adapter" \
		--level execute --target "$vendor" --url "$url" --out "$(native "$WORK/tck-java-$vendor")" 2>&1) || status=$?
	printf '%s\n' "$tck" > "$WORK/java-tck-$vendor.txt"
	[ "$status" -eq 0 ] || tck_failures "$WORK/tck-java-$vendor"
	expect "TCK Execute $vendor with the Java adapter exit status" "$status" 0
	if [ "$vendor" = duckdb ]; then want="$JAVA_DRIVER_DUCKDB_TCK"; else want="$JAVA_DRIVER_LANCEDB_TCK"; fi
	expect "TCK Execute $vendor with the Java adapter" "$(grep -o '^[0-9]* checks, [0-9]* cases: .* skipped' <<< "$tck")" "$want"
done

finish
