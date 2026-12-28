#!/usr/bin/env bash
# Job "java-drivers-servers": the Java Qdrant and pgvector drivers of VDBC (vdbc-java/drivers), Tier 1
# (SPEC 4), against the servers of the generated docker-compose files, which the CI job runs as service containers
# (Qdrant 1.20.0: REST 6333, gRPC 6334, key VECDSL_QDRANT_API_KEY; PostgreSQL 18 with pgvector 0.8.7: 127.0.0.1:5432,
# database vecdsl, user postgres, password VECDSL_PGVECTOR_PASSWORD). The SDK jars from Maven Central (mvn
# dependency:copy-dependencies of the generated programs' pom.xml) checked by name and SHA-256 against
# vdbc-java/drivers/<vendor>/jars.sha256; the old SDKs of T-VER-2 (mvn dependency:get); the shipped runtimes against the
# generator (tools/sync_runtime.py --check, the four drivers); check.sh qdrant pgvector (javac --release 21 -Xlint:all
# -Werror, the jars, the unit tests with their server cases); the TCK at level Execute for both vendors with the Java
# adapter through the unchanged runner, which resets the server between cases with tcklib/servers.py (qdrant-client and
# psycopg are installed for it). Needs vecdsl-cli/target/vecdsl-cli.jar from the job build-cli (or VECDSL_CLI_JAR), a
# JDK 21, Maven and Python 3.11 or later. Without the servers (ci/run_all.sh on a machine without them) the step reports
# "skipped" and passes, unless VECDSL_CI_SERVERS=1 (the CI job), where a missing server fails it.
# shellcheck source=lib.sh
source "$(dirname "$0")/lib.sh"

qdrant_url="${VECDSL_TCK_QDRANT_URL:-vecdsl:qdrant:http://localhost:6333}"
pgvector_url="${VECDSL_TCK_PGVECTOR_URL:-vecdsl:pgvector:postgresql://postgres@127.0.0.1:5432/vecdsl}"
rest="${qdrant_url#vecdsl:qdrant:}"
ready=1
for attempt in $(seq 1 30); do
	if curl -fsS "$rest/readyz" > /dev/null 2>&1 && "$PYTHON" -c "import socket; socket.create_connection(('127.0.0.1', 5432), 2).close()" > /dev/null 2>&1; then
		ready=0
		break
	fi
	sleep 2
done
if [ "$ready" -ne 0 ]; then
	if [ "${VECDSL_CI_SERVERS:-0}" = 1 ]; then
		expect "the Qdrant server ($rest/readyz) and PostgreSQL (127.0.0.1:5432) answer" "no" "yes"
		finish
	fi
	echo "skipped: no Qdrant server at $rest or no PostgreSQL at 127.0.0.1:5432 (docker compose of org.ftn.vecDSL.tests/generated/{qdrant,pgvector})"
	exit 0
fi
export VECDSL_QDRANT_API_KEY="${VECDSL_QDRANT_API_KEY:-vecdsl-local-key}"
: "${VECDSL_PGVECTOR_PASSWORD:?set VECDSL_PGVECTOR_PASSWORD (the password of the pgvector server)}"
export VECDSL_PGVECTOR_PASSWORD

status=0
"$PYTHON" -m pip install -q "qdrant-client==1.20.0" "psycopg[binary]==3.3.9" > "$WORK/java-drivers-servers-pip.txt" 2>&1 || status=$?
expect "pip install qdrant-client psycopg (tcklib/servers.py) exit status" "$status" 0
export VECDSL_TCK_PYTHON="$PYTHON"

export VECDSL_CLI_JAR="${VECDSL_CLI_JAR:-$(native "$ROOT/vecdsl-cli/target/vecdsl-cli.jar")}"
jars="$ROOT/vdbc-java/drivers/target/jars"
mkdir -p "$jars"
export VECDSL_JAVA_JARS="$(native "$jars")"
for vendor in qdrant pgvector; do
	status=0
	(cd "$ROOT/org.ftn.vecDSL.tests/generated/$vendor/java" && mvn -q -B dependency:copy-dependencies \
		-DoutputDirectory="$(native "$jars")") > "$WORK/java-drivers-servers-mvn-$vendor.txt" 2>&1 || status=$?
	expect "mvn dependency:copy-dependencies ($vendor) exit status" "$status" 0
done
for coordinates in io.qdrant:client:1.19.0 org.postgresql:postgresql:42.7.13; do
	status=0
	mvn -q -B dependency:get -Dtransitive=false -Dartifact="$coordinates" > "$WORK/java-drivers-servers-old-sdk.txt" 2>&1 || status=$?
	expect "the old SDK of T-VER-2, $coordinates (mvn dependency:get) exit status" "$status" 0
done

status=0
(cd "$ROOT" && "$PYTHON" vdbc-java/drivers/tools/sync_runtime.py --check) > "$WORK/java-drivers-servers-sync.txt" 2>&1 || status=$?
expect "sync_runtime.py --check exit status" "$status" 0

status=0
check=$(VECDSL_TEST_QDRANT_URL="$rest" VECDSL_TEST_PGVECTOR_URL="${pgvector_url#vecdsl:pgvector:}" \
	bash "$ROOT/vdbc-java/drivers/check.sh" qdrant pgvector 2>&1) || status=$?
printf '%s\n' "$check" > "$WORK/java-drivers-servers-check.txt"
expect "vdbc-java/drivers/check.sh qdrant pgvector exit status" "$status" 0
for vendor in qdrant pgvector; do
	got=$(grep -o "unit tests (java driver $vendor): [0-9]* passed, [0-9]* failed, [0-9]* skipped" <<< "$check" | head -n 1 | sed 's/.*: \([0-9]*\) passed, \([0-9]*\) failed, \([0-9]*\) skipped/\1\/\2\/\3/')
	if [ "$vendor" = qdrant ]; then want="$JAVA_DRIVER_QDRANT_TESTS"; else want="$JAVA_DRIVER_PGVECTOR_TESTS"; fi
	expect "java driver $vendor unit tests against the server (passed/failed/skipped)" "$got" "$want"
done

for vendor in qdrant pgvector; do
	classpath=$(cd "$ROOT" && bash vdbc-java/tck/adapter.sh "$vendor" --classpath < /dev/null | tail -n 1)
	if [ "$vendor" = qdrant ]; then url="$qdrant_url"; want="$JAVA_DRIVER_QDRANT_TCK"; else url="$pgvector_url"; want="$JAVA_DRIVER_PGVECTOR_TCK"; fi
	status=0
	tck=$(cd "$ROOT" && "$PYTHON" vdbc-tck/run_tck.py --host java \
		--adapter "java -cp \"$classpath\" org.ftn.vecdsl.vdbc.tck.Adapter" \
		--level execute --target "$vendor" --url "$url" --out "$(native "$WORK/tck-java-$vendor")" 2>&1) || status=$?
	printf '%s\n' "$tck" > "$WORK/java-tck-$vendor.txt"
	[ "$status" -eq 0 ] || tck_failures "$WORK/tck-java-$vendor"
	expect "TCK Execute $vendor with the Java adapter exit status" "$status" 0
	expect "TCK Execute $vendor with the Java adapter" "$(grep -o '^[0-9]* checks, [0-9]* cases: .* skipped' <<< "$tck")" "$want"
done

finish
