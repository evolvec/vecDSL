#!/usr/bin/env bash
# Job "java-drivers-opensearch-redis": the Java OpenSearch and Redis drivers of VDBC (vdbc-java/drivers),
# Tier 2 (SPEC 4), as the Python drivers of both vendors, which CI tests without a vendor server (job drivers). The
# generated Java projects come first (the workflow runs bash ci/gen-java-projects.sh opensearch redis before this
# script: org.ftn.vecDSL.tests/generated is not in git). The SDK jars from Maven Central (mvn
# dependency:copy-dependencies of the generated programs' pom.xml) checked by name and SHA-256 against
# vdbc-java/drivers/<vendor>/jars.sha256; the old SDKs of T-VER-2 (mvn dependency:get); the shipped runtimes against the
# generator (tools/sync_runtime.py --check, OpenSearch's Shapes too); check.sh opensearch redis (javac --release 21
# -Xlint:all -Werror; the jars; the unit tests against fake servers in the test JVM). Release time (a server of the
# generated docker-compose files): with VECDSL_TCK_OPENSEARCH_URL (vecdsl:opensearch:http://127.0.0.1:9201, the admin
# password in VECDSL_OPENSEARCH_PASSWORD) or VECDSL_TCK_REDIS_URL (vecdsl:redis:redis://127.0.0.1:6379, the password in
# VECDSL_REDIS_PASSWORD) set, also the unit tests' server cases and the TCK at level Execute for that vendor with the
# Java adapter through the unchanged runner, which resets the server between cases with tcklib/servers.py
# (opensearch-py and redis are installed for it). Needs vecdsl-cli/target/vecdsl-cli.jar from the job build-cli (or
# VECDSL_CLI_JAR), a JDK 21, Maven and Python 3.11 or later.
# shellcheck source=lib.sh
source "$(dirname "$0")/lib.sh"

export VECDSL_CLI_JAR="${VECDSL_CLI_JAR:-$(native "$ROOT/vecdsl-cli/target/vecdsl-cli.jar")}"
jars="$ROOT/vdbc-java/drivers/target/jars"
mkdir -p "$jars"
export VECDSL_JAVA_JARS="$(native "$jars")"
old_sdks="org.opensearch.client:opensearch-java:3.9.0 redis.clients:jedis:7.5.3"
for vendor in opensearch redis; do
	status=0
	(cd "$ROOT/org.ftn.vecDSL.tests/generated/$vendor/java" && mvn -q -B dependency:copy-dependencies \
		-DoutputDirectory="$(native "$jars")") > "$WORK/java-drivers-or-mvn-$vendor.txt" 2>&1 || status=$?
	expect "mvn dependency:copy-dependencies ($vendor) exit status" "$status" 0
done
for coordinates in $old_sdks; do
	status=0
	mvn -q -B dependency:get -Dtransitive=false -Dartifact="$coordinates" > "$WORK/java-drivers-or-old-sdk.txt" 2>&1 || status=$?
	expect "the old SDK of T-VER-2, $coordinates (mvn dependency:get) exit status" "$status" 0
done

status=0
sync=$(cd "$ROOT" && "$PYTHON" vdbc-java/drivers/tools/sync_runtime.py --check 2>&1) || status=$?
printf '%s\n' "$sync" > "$WORK/java-drivers-or-sync.txt"
expect "sync_runtime.py --check exit status" "$status" 0

os_url="${VECDSL_TCK_OPENSEARCH_URL:-}"
redis_url="${VECDSL_TCK_REDIS_URL:-}"
[ -n "$os_url" ] && export VECDSL_TEST_OPENSEARCH_URL="${os_url#vecdsl:opensearch:}"
[ -n "$redis_url" ] && export VECDSL_TEST_REDIS_URL="${redis_url#vecdsl:redis:}"
status=0
check=$(bash "$ROOT/vdbc-java/drivers/check.sh" opensearch redis 2>&1) || status=$?
printf '%s\n' "$check" > "$WORK/java-drivers-or-check.txt"
expect "vdbc-java/drivers/check.sh opensearch redis exit status" "$status" 0
for vendor in opensearch redis; do
	counts=$(grep -o "unit tests (java driver $vendor): [0-9]* passed, [0-9]* failed, [0-9]* skipped" <<< "$check" | head -n 1 \
		| sed 's/.*: \([0-9]*\) passed, \([0-9]*\) failed, \([0-9]*\) skipped/\1\/\2\/\3/')
	if [ "$vendor" = opensearch ]; then want="$JAVA_DRIVER_OPENSEARCH_TESTS"; url="$os_url"; else want="$JAVA_DRIVER_REDIS_TESTS"; url="$redis_url"; fi
	if [ -n "$url" ]; then
		# with a server, the server cases run too: the skipped ones are counted as passed
		want=$(awk -F/ '{print $1 + $3 "/" $2 "/0"}' <<< "$want")
	fi
	expect "java driver $vendor unit tests (passed/failed/skipped)" "$counts" "$want"
done

if [ -n "$os_url$redis_url" ]; then
	status=0
	"$PYTHON" -m pip install -q "opensearch-py>=3.2.0,<3.3" "redis>=8.1.0,<8.2" > "$WORK/java-drivers-or-pip.txt" 2>&1 || status=$?
	expect "pip install opensearch-py redis (tcklib/servers.py) exit status" "$status" 0
	export VECDSL_TCK_PYTHON="$PYTHON"
	old="$ROOT/vdbc-java/drivers/target/old-sdk"
	mkdir -p "$old"
	for coordinates in $old_sdks; do
		mvn -q -B dependency:copy -Dartifact="$coordinates" -DoutputDirectory="$(native "$old")" > /dev/null 2>&1 || true
	done
	export VECDSL_TCK_OLD_SDK="$(native "$old")"
fi
for vendor in opensearch redis; do
	if [ "$vendor" = opensearch ]; then url="$os_url"; want="$JAVA_DRIVER_OPENSEARCH_TCK"; else url="$redis_url"; want="$JAVA_DRIVER_REDIS_TCK"; fi
	if [ -z "$url" ]; then
		echo "skipped: TCK Execute $vendor with the Java adapter (Tier 2: release time, set VECDSL_TCK_${vendor^^}_URL)"
		continue
	fi
	# the adapter as a java command (a "bash" word would find Windows' System32 bash.exe before Git's)
	classpath=$(cd "$ROOT" && bash vdbc-java/tck/adapter.sh "$vendor" --classpath | tail -n 1)
	status=0
	tck=$(cd "$ROOT" && "$PYTHON" vdbc-tck/run_tck.py --host java \
		--adapter "java -cp $classpath org.ftn.vecdsl.vdbc.tck.Adapter" \
		--level execute --target "$vendor" --url "$url" --out "$(native "$WORK/tck-java-$vendor")" 2>&1) || status=$?
	printf '%s\n' "$tck" > "$WORK/java-tck-$vendor.txt"
	[ "$status" -eq 0 ] || tck_failures "$WORK/tck-java-$vendor"
	expect "TCK Execute $vendor with the Java adapter exit status" "$status" 0
	expect "TCK Execute $vendor with the Java adapter" "$(grep -o '^[0-9]* checks, [0-9]* cases: .* skipped' <<< "$tck")" "$want"
done

finish
