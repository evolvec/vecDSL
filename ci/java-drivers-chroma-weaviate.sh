#!/usr/bin/env bash
# Job "java-drivers-chroma-weaviate": the Java Chroma and Weaviate drivers of VDBC (vdbc-java/drivers),
# Tier 1 (SPEC 4) as their Python and TypeScript drivers, against the servers of the generated docker-compose files,
# which the CI job runs as service containers (chromadb/chroma:1.5.9 on 8000, no authentication; Weaviate 1.40.4: REST
# 8080, gRPC 50051, anonymous access). The SDK jars from Maven Central (mvn dependency:copy-dependencies of the
# generated programs' pom.xml, which ci/gen-java-projects.sh chroma weaviate writes on a fresh checkout) checked by
# name and SHA-256 against vdbc-java/drivers/<vendor>/jars.sha256 (Chroma's generated Java code has no Chroma SDK: its
# project copies Gson 2.13.2, error_prone_annotations and slf4j; Weaviate's copies client6 6.3.1 and its 37 jars); the
# old libraries of T-VER-2 (mvn dependency:get: Gson 2.12.1, client6 6.2.1); the shipped runtimes against the
# generator (tools/sync_runtime.py --check); check.sh chroma weaviate (javac --release 21 -Xlint:all -Werror, the jars,
# the unit tests with their server cases); the TCK at level Execute for both vendors with the Java adapter through the
# unchanged runner, which resets the servers between cases with tcklib/servers.py (chromadb-client and weaviate-client
# installed for it). Needs vecdsl-cli/target/vecdsl-cli.jar from the job build-cli (or VECDSL_CLI_JAR), a JDK 21, Maven
# and Python 3.11 or later. Without the servers (ci/run_all.sh on a machine without them) the step reports "skipped"
# and passes, unless VECDSL_CI_SERVERS=1 (the CI job), where a missing server fails it. Weaviate keeps a backup it
# cannot delete: the TCK line is that of a fresh server volume, which every CI job has.
# shellcheck source=lib.sh
source "$(dirname "$0")/lib.sh"

chroma_url="${VECDSL_TCK_CHROMA_URL:-vecdsl:chroma:http://localhost:8000}"
weaviate_url="${VECDSL_TCK_WEAVIATE_URL:-vecdsl:weaviate:http://localhost:8080}"
chroma_rest="${chroma_url#vecdsl:chroma:}"
weaviate_rest="${weaviate_url#vecdsl:weaviate:}"
ready=1
for attempt in $(seq 1 45); do
	if curl -fsS "$chroma_rest/api/v2/heartbeat" > /dev/null 2>&1 && curl -fsS "$weaviate_rest/v1/.well-known/ready" > /dev/null 2>&1; then
		ready=0
		break
	fi
	sleep 2
done
if [ "$ready" -ne 0 ]; then
	if [ "${VECDSL_CI_SERVERS:-0}" = 1 ]; then
		expect "the Chroma server ($chroma_rest/api/v2/heartbeat) and the Weaviate server ($weaviate_rest/v1/.well-known/ready) answer" "no" "yes"
		finish
	fi
	echo "skipped: no Chroma server at $chroma_rest or no Weaviate server at $weaviate_rest (docker compose of org.ftn.vecDSL.tests/generated/{chroma,weaviate})"
	exit 0
fi

status=0
"$PYTHON" -m pip install -q "chromadb-client==1.5.9" "weaviate-client>=4.24.1,<4.25" > "$WORK/java-drivers-chroma-weaviate-pip.txt" 2>&1 || status=$?
expect "pip install chromadb-client weaviate-client (tcklib/servers.py) exit status" "$status" 0
export VECDSL_TCK_PYTHON="$PYTHON"

export VECDSL_CLI_JAR="${VECDSL_CLI_JAR:-$(native "$ROOT/vecdsl-cli/target/vecdsl-cli.jar")}"
jars="$ROOT/vdbc-java/drivers/target/jars"
mkdir -p "$jars"
export VECDSL_JAVA_JARS="$(native "$jars")"
for vendor in chroma weaviate; do
	status=0
	(cd "$ROOT/org.ftn.vecDSL.tests/generated/$vendor/java" && mvn -q -B dependency:copy-dependencies \
		-DoutputDirectory="$(native "$jars")") > "$WORK/java-drivers-chroma-weaviate-mvn-$vendor.txt" 2>&1 || status=$?
	expect "mvn dependency:copy-dependencies ($vendor) exit status" "$status" 0
done
for coordinates in com.google.code.gson:gson:2.12.1 io.weaviate:client6:6.2.1; do
	status=0
	mvn -q -B dependency:get -Dtransitive=false -Dartifact="$coordinates" > "$WORK/java-drivers-chroma-weaviate-old-sdk.txt" 2>&1 || status=$?
	expect "the old library of T-VER-2, $coordinates (mvn dependency:get) exit status" "$status" 0
done

status=0
(cd "$ROOT" && "$PYTHON" vdbc-java/drivers/tools/sync_runtime.py --check) > "$WORK/java-drivers-chroma-weaviate-sync.txt" 2>&1 || status=$?
expect "sync_runtime.py --check exit status" "$status" 0

status=0
check=$(VECDSL_TEST_CHROMA_URL="$chroma_rest" VECDSL_TEST_WEAVIATE_URL="$weaviate_rest" \
	bash "$ROOT/vdbc-java/drivers/check.sh" chroma weaviate 2>&1) || status=$?
printf '%s\n' "$check" > "$WORK/java-drivers-chroma-weaviate-check.txt"
expect "vdbc-java/drivers/check.sh chroma weaviate exit status" "$status" 0
for vendor in chroma weaviate; do
	got=$(grep -o "unit tests (java driver $vendor): [0-9]* passed, [0-9]* failed, [0-9]* skipped" <<< "$check" | head -n 1 | sed 's/.*: \([0-9]*\) passed, \([0-9]*\) failed, \([0-9]*\) skipped/\1\/\2\/\3/')
	if [ "$vendor" = chroma ]; then want="$JAVA_DRIVER_CHROMA_TESTS"; else want="$JAVA_DRIVER_WEAVIATE_TESTS"; fi
	expect "java driver $vendor unit tests against the server (passed/failed/skipped)" "$got" "$want"
done

for vendor in chroma weaviate; do
	classpath=$(cd "$ROOT" && bash vdbc-java/tck/adapter.sh "$vendor" --classpath < /dev/null | tail -n 1)
	# relative to the root, where the runner starts the adapter: the runner splits --adapter into words, so a root whose
	# path has a space still works (the Java adapter makes the entries absolute for its child JVMs)
	rootform=$(cd "$ROOT" && { pwd -W 2> /dev/null || pwd; })
	classpath=${classpath//"$rootform/"/}
	if [ "$vendor" = chroma ]; then url="$chroma_url"; want="$JAVA_DRIVER_CHROMA_TCK"; else url="$weaviate_url"; want="$JAVA_DRIVER_WEAVIATE_TCK"; fi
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
