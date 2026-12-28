#!/usr/bin/env bash
# Job "java-drivers-pinecone-oracledb": the Java Pinecone and Oracle drivers of VDBC (vdbc-java/drivers), Tier 2
# (SPEC 4), as the Python drivers of both vendors, which CI tests without a vendor server (job drivers). The SDK jars of
# the generated programs' pom.xml (mvn dependency:copy-dependencies: ojdbc17 23.26.4.0.0 and Gson 2.13.2 for Oracle;
# Pinecone has no vendor SDK, only Gson 2.13.2) checked by name and SHA-256 against
# vdbc-java/drivers/<vendor>/jars.sha256; the old SDK of T-VER-2 for Oracle (mvn dependency:get; none for Pinecone); the
# shipped runtimes against the generator (tools/sync_runtime.py --check); check.sh pinecone oracledb (javac --release 21
# -Xlint:all -Werror; the jars; the unit tests: Pinecone's against a control plane in the test JVM and against the
# Python driver's stateful stub of API 2026-07, run by $PYTHON; Oracle's against a fake JDBC connection in the test
# JVM). Release time: with VECDSL_TCK_ORACLEDB_URL (vecdsl:oracledb:127.0.0.1:1521/FREEPDB1, the container of the
# generated compose file; the user in VECDSL_ORACLEDB_USER, default VECDSL, the password in VECDSL_ORACLEDB_PASSWORD) set,
# also the unit tests' server cases and the TCK at level Execute for Oracle with the Java adapter through the unchanged
# runner, which resets the server between cases with tcklib/servers.py (python-oracledb installed for it). Pinecone has no
# server in CI: its TCK runs only by hand against a Starter project (it needs a secret and spends write units). Needs
# vecdsl-cli/target/vecdsl-cli.jar from the job build-cli (or VECDSL_CLI_JAR), the generated Java projects
# (ci/gen-java-projects.sh pinecone oracledb), a JDK 21, Maven and Python 3.11 or later. shellcheck source=lib.sh
source "$(dirname "$0")/lib.sh"

export VECDSL_CLI_JAR="${VECDSL_CLI_JAR:-$(native "$ROOT/vecdsl-cli/target/vecdsl-cli.jar")}"
jars="$ROOT/vdbc-java/drivers/target/jars"
mkdir -p "$jars"
export VECDSL_JAVA_JARS="$(native "$jars")"
for vendor in pinecone oracledb; do
	status=0
	(cd "$ROOT/org.ftn.vecDSL.tests/generated/$vendor/java" && mvn -q -B dependency:copy-dependencies \
		-DoutputDirectory="$(native "$jars")") > "$WORK/java-drivers-po-mvn-$vendor.txt" 2>&1 || status=$?
	expect "mvn dependency:copy-dependencies ($vendor) exit status" "$status" 0
done
old_sdk="com.oracle.database.jdbc:ojdbc17:23.26.3.0.0"
status=0
mvn -q -B dependency:get -Dtransitive=false -Dartifact="$old_sdk" > "$WORK/java-drivers-po-old-sdk.txt" 2>&1 || status=$?
expect "the old SDK of T-VER-2, $old_sdk (mvn dependency:get) exit status" "$status" 0

status=0
sync=$(cd "$ROOT" && "$PYTHON" vdbc-java/drivers/tools/sync_runtime.py --check 2>&1) || status=$?
printf '%s\n' "$sync" > "$WORK/java-drivers-po-sync.txt"
expect "sync_runtime.py --check exit status" "$status" 0

oracledb_url="${VECDSL_TCK_ORACLEDB_URL:-}"
[ -n "$oracledb_url" ] && export VECDSL_TEST_ORACLEDB_URL="${oracledb_url#vecdsl:oracledb:}"
export VECDSL_TCK_PYTHON="$PYTHON"
status=0
check=$(bash "$ROOT/vdbc-java/drivers/check.sh" pinecone oracledb 2>&1) || status=$?
printf '%s\n' "$check" > "$WORK/java-drivers-po-check.txt"
expect "vdbc-java/drivers/check.sh pinecone oracledb exit status" "$status" 0
for vendor in pinecone oracledb; do
	counts=$(grep -o "unit tests (java driver $vendor): [0-9]* passed, [0-9]* failed, [0-9]* skipped" <<< "$check" | head -n 1 \
		| sed 's/.*: \([0-9]*\) passed, \([0-9]*\) failed, \([0-9]*\) skipped/\1\/\2\/\3/')
	if [ "$vendor" = pinecone ]; then want="$JAVA_DRIVER_PINECONE_TESTS"; url=""; else want="$JAVA_DRIVER_ORACLEDB_TESTS"; url="$oracledb_url"; fi
	if [ -n "$url" ]; then
		# with a server, the server cases run too: the skipped ones are counted as passed
		want=$(awk -F/ '{print $1 + $3 "/" $2 "/0"}' <<< "$want")
	fi
	expect "java driver $vendor unit tests (passed/failed/skipped)" "$counts" "$want"
done

if [ -z "$oracledb_url" ]; then
	echo "skipped: TCK Execute oracledb with the Java adapter (Tier 2: release time, set VECDSL_TCK_ORACLEDB_URL)"
	echo "skipped: TCK Execute pinecone with the Java adapter (a Starter project and its key, by hand)"
	finish
	exit
fi
status=0
# tcklib/servers.py resets Oracle with python-oracledb (thin mode)
"$PYTHON" -m pip install -q "oracledb==26.1.0" > "$WORK/java-drivers-po-pip.txt" 2>&1 || status=$?
expect "pip install oracledb (tcklib/servers.py) exit status" "$status" 0
old="$ROOT/vdbc-java/drivers/target/old-sdk"
mkdir -p "$old"
mvn -q -B dependency:copy -Dartifact="$old_sdk" -DoutputDirectory="$(native "$old")" > "$WORK/java-drivers-po-old-copy.txt" 2>&1 || true
export VECDSL_TCK_OLD_SDK="$(native "$old")"
# the adapter as a java command (a "bash" word would find Windows' System32 bash.exe before Git's), its class path in
# CLASSPATH: run_tck.py splits the --adapter line into words, so a checkout path with a space would break it
classpath=$(cd "$ROOT" && bash vdbc-java/tck/adapter.sh oracledb --classpath | tail -n 1)
status=0
tck=$(cd "$ROOT" && CLASSPATH="$classpath" "$PYTHON" vdbc-tck/run_tck.py --host java \
	--adapter "java --add-opens=java.base/java.nio=ALL-UNNAMED org.ftn.vecdsl.vdbc.tck.Adapter" \
	--level execute --target oracledb --url "$oracledb_url" --out "$(native "$WORK/tck-java-oracledb")" 2>&1) || status=$?
printf '%s\n' "$tck" > "$WORK/java-tck-oracledb.txt"
expect "TCK Execute oracledb with the Java adapter exit status" "$status" 0
expect "TCK Execute oracledb with the Java adapter" "$(grep -o '^[0-9]* checks, [0-9]* cases: .* skipped' <<< "$tck")" \
	"$JAVA_DRIVER_ORACLEDB_TCK"
echo "skipped: TCK Execute pinecone with the Java adapter (a Starter project and its key, by hand)"

finish
