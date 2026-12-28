#!/usr/bin/env bash
# Job "java-drivers-milvus-elasticsearch": the Java Milvus and Elasticsearch drivers of VDBC (vdbc-java/drivers, session
# AS), Tier 2 (SPEC 4), as the Python drivers of both vendors, which CI tests without a vendor server (job drivers). The
# SDK jars from Maven Central (mvn dependency:copy-dependencies of the generated programs' pom.xml) checked by name and
# SHA-256 against vdbc-java/drivers/<vendor>/jars.sha256; the old SDKs of T-VER-2 (mvn dependency:get); the shipped
# runtimes against the generator (tools/sync_runtime.py --check); check.sh milvus elasticsearch (javac --release 21
# -Xlint:all -Werror, the Milvus runtime copy without the deprecation lint; the jars; the unit tests, Elasticsearch's
# against a fake server in the test JVM). Release time (a server of the generated docker-compose files): with
# VECDSL_TCK_MILVUS_URL (vecdsl:milvus:http://localhost:19530) or VECDSL_TCK_ELASTICSEARCH_URL
# (vecdsl:elasticsearch:http://127.0.0.1:9200, the password in VECDSL_ELASTICSEARCH_PASSWORD) set, also the unit tests'
# server cases and the TCK at level Execute for that vendor with the Java adapter through the unchanged runner, which
# resets the server between cases with tcklib/servers.py (pymilvus and elasticsearch are installed for it). Needs
# vecdsl-cli/target/vecdsl-cli.jar from the job build-cli (or VECDSL_CLI_JAR), a JDK 21, Maven and Python 3.11 or later.
# shellcheck source=lib.sh
source "$(dirname "$0")/lib.sh"

export VECDSL_CLI_JAR="${VECDSL_CLI_JAR:-$(native "$ROOT/vecdsl-cli/target/vecdsl-cli.jar")}"
jars="$ROOT/vdbc-java/drivers/target/jars"
mkdir -p "$jars"
export VECDSL_JAVA_JARS="$(native "$jars")"
for vendor in milvus elasticsearch; do
	status=0
	(cd "$ROOT/org.ftn.vecDSL.tests/generated/$vendor/java" && mvn -q -B dependency:copy-dependencies \
		-DoutputDirectory="$(native "$jars")") > "$WORK/java-drivers-me-mvn-$vendor.txt" 2>&1 || status=$?
	expect "mvn dependency:copy-dependencies ($vendor) exit status" "$status" 0
done
for coordinates in io.milvus:milvus-sdk-java:2.6.0 co.elastic.clients:elasticsearch-java:9.4.0; do
	status=0
	mvn -q -B dependency:get -Dtransitive=false -Dartifact="$coordinates" > "$WORK/java-drivers-me-old-sdk.txt" 2>&1 || status=$?
	expect "the old SDK of T-VER-2, $coordinates (mvn dependency:get) exit status" "$status" 0
done

status=0
sync=$(cd "$ROOT" && "$PYTHON" vdbc-java/drivers/tools/sync_runtime.py --check 2>&1) || status=$?
printf '%s\n' "$sync" > "$WORK/java-drivers-me-sync.txt"
expect "sync_runtime.py --check exit status" "$status" 0

milvus_url="${VECDSL_TCK_MILVUS_URL:-}"
es_url="${VECDSL_TCK_ELASTICSEARCH_URL:-}"
[ -n "$milvus_url" ] && export VECDSL_TEST_MILVUS_URL="${milvus_url#vecdsl:milvus:}"
[ -n "$es_url" ] && export VECDSL_TEST_ELASTICSEARCH_URL="${es_url#vecdsl:elasticsearch:}"
status=0
check=$(bash "$ROOT/vdbc-java/drivers/check.sh" milvus elasticsearch 2>&1) || status=$?
printf '%s\n' "$check" > "$WORK/java-drivers-me-check.txt"
expect "vdbc-java/drivers/check.sh milvus elasticsearch exit status" "$status" 0
for vendor in milvus elasticsearch; do
	counts=$(grep -o "unit tests (java driver $vendor): [0-9]* passed, [0-9]* failed, [0-9]* skipped" <<< "$check" | head -n 1 \
		| sed 's/.*: \([0-9]*\) passed, \([0-9]*\) failed, \([0-9]*\) skipped/\1\/\2\/\3/')
	if [ "$vendor" = milvus ]; then want="$JAVA_DRIVER_MILVUS_TESTS"; url="$milvus_url"; else want="$JAVA_DRIVER_ELASTICSEARCH_TESTS"; url="$es_url"; fi
	if [ -n "$url" ]; then
		# with a server, the server cases run too: the skipped ones are counted as passed
		want=$(awk -F/ '{print $1 + $3 "/" $2 "/0"}' <<< "$want")
	fi
	expect "java driver $vendor unit tests (passed/failed/skipped)" "$counts" "$want"
done

if [ -n "$milvus_url$es_url" ]; then
	status=0
	"$PYTHON" -m pip install -q "pymilvus==3.0.3" "elasticsearch==9.5.1" > "$WORK/java-drivers-me-pip.txt" 2>&1 || status=$?
	expect "pip install pymilvus elasticsearch (tcklib/servers.py) exit status" "$status" 0
	export VECDSL_TCK_PYTHON="$PYTHON"
	old="$ROOT/vdbc-java/drivers/target/old-sdk"
	mkdir -p "$old"
	for coordinates in io.milvus:milvus-sdk-java:2.6.0 co.elastic.clients:elasticsearch-java:9.4.0; do
		mvn -q -B dependency:copy -Dartifact="$coordinates" -DoutputDirectory="$(native "$old")" > /dev/null 2>&1 || true
	done
	export VECDSL_TCK_OLD_SDK="$(native "$old")"
fi
for vendor in milvus elasticsearch; do
	if [ "$vendor" = milvus ]; then url="$milvus_url"; want="$JAVA_DRIVER_MILVUS_TCK"; else url="$es_url"; want="$JAVA_DRIVER_ELASTICSEARCH_TCK"; fi
	if [ -z "$url" ]; then
		echo "skipped: TCK Execute $vendor with the Java adapter (Tier 2: release time, set VECDSL_TCK_${vendor^^}_URL)"
		continue
	fi
	# the adapter as a java command (a "bash" word would find Windows' System32 bash.exe before Git's)
	classpath=$(cd "$ROOT" && bash vdbc-java/tck/adapter.sh "$vendor" --classpath | tail -n 1)
	status=0
	tck=$(cd "$ROOT" && "$PYTHON" vdbc-tck/run_tck.py --host java \
		--adapter "java --add-opens=java.base/java.nio=ALL-UNNAMED -cp $classpath org.ftn.vecdsl.vdbc.tck.Adapter" \
		--level execute --target "$vendor" --url "$url" --out "$(native "$WORK/tck-java-$vendor")" 2>&1) || status=$?
	printf '%s\n' "$tck" > "$WORK/java-tck-$vendor.txt"
	expect "TCK Execute $vendor with the Java adapter exit status" "$status" 0
	expect "TCK Execute $vendor with the Java adapter" "$(grep -o '^[0-9]* checks, [0-9]* cases: .* skipped' <<< "$tck")" "$want"
done

finish
