#!/usr/bin/env bash
# Job "java-drivers-mongodb-vespa": the Java MongoDB and Vespa drivers of VDBC (vdbc-java/drivers), Tier 2
# (SPEC 4), as the Python drivers of both vendors, which CI tests without a vendor server (job drivers). The SDK jars of
# the generated programs' pom.xml (mvn dependency:copy-dependencies: mongodb-driver-sync 5.14.0 with driver-core, bson,
# bson-record-codec and Gson 2.13.2; Vespa has no vendor SDK, only Gson 2.14.0) checked by name and SHA-256
# against vdbc-java/drivers/<vendor>/jars.sha256; the old SDK of T-VER-2 for MongoDB (mvn dependency:get; none for Vespa);
# the shipped runtimes, MongoDB's Shapes.java included, against the generator (tools/sync_runtime.py --check);
# check.sh mongodb vespa (javac --release 21 -Xlint:all -Werror; the jars; the unit tests, MongoDB's against a wire-level
# stand-in and Vespa's against a fake node in the test JVM). Release time (a server of the generated docker-compose
# files): with VECDSL_TCK_MONGODB_URL (vecdsl:mongodb:mongodb://127.0.0.1:27017/?directConnection=true; the user and password in
# VECDSL_MONGODB_USER and VECDSL_MONGODB_PASSWORD) or VECDSL_TCK_VESPA_URL (vecdsl:vespa:http://127.0.0.1:8090, the
# config server in VECDSL_VESPA_CONFIG_URL, default port 19071) set, also the unit tests' server cases and the TCK at
# level Execute for that vendor with the Java adapter through the unchanged runner, which resets the server between
# cases with tcklib/servers.py (pymongo and the Python Vespa driver's runtime are installed for it). Needs
# vecdsl-cli/target/vecdsl-cli.jar from the job build-cli (or VECDSL_CLI_JAR), the generated Java projects
# (ci/gen-java-projects.sh mongodb vespa), a JDK 21, Maven and Python 3.11 or later.
# shellcheck source=lib.sh
source "$(dirname "$0")/lib.sh"

export VECDSL_CLI_JAR="${VECDSL_CLI_JAR:-$(native "$ROOT/vecdsl-cli/target/vecdsl-cli.jar")}"
jars="$ROOT/vdbc-java/drivers/target/jars"
mkdir -p "$jars"
export VECDSL_JAVA_JARS="$(native "$jars")"
for vendor in mongodb vespa; do
	status=0
	(cd "$ROOT/org.ftn.vecDSL.tests/generated/$vendor/java" && mvn -q -B dependency:copy-dependencies \
		-DoutputDirectory="$(native "$jars")") > "$WORK/java-drivers-mv-mvn-$vendor.txt" 2>&1 || status=$?
	expect "mvn dependency:copy-dependencies ($vendor) exit status" "$status" 0
done
old_sdk="org.mongodb:mongodb-driver-sync:5.13.0"
status=0
mvn -q -B dependency:get -Dtransitive=false -Dartifact="$old_sdk" > "$WORK/java-drivers-mv-old-sdk.txt" 2>&1 || status=$?
expect "the old SDK of T-VER-2, $old_sdk (mvn dependency:get) exit status" "$status" 0

status=0
sync=$(cd "$ROOT" && "$PYTHON" vdbc-java/drivers/tools/sync_runtime.py --check 2>&1) || status=$?
printf '%s\n' "$sync" > "$WORK/java-drivers-mv-sync.txt"
expect "sync_runtime.py --check exit status" "$status" 0

mongodb_url="${VECDSL_TCK_MONGODB_URL:-}"
vespa_url="${VECDSL_TCK_VESPA_URL:-}"
[ -n "$mongodb_url" ] && export VECDSL_TEST_MONGODB_URL="${mongodb_url#vecdsl:mongodb:}"
[ -n "$vespa_url" ] && export VECDSL_TEST_VESPA_URL="${vespa_url#vecdsl:vespa:}"
[ -n "$vespa_url" ] && [ -n "${VECDSL_VESPA_CONFIG_URL:-}" ] && export VECDSL_TEST_VESPA_CONFIG_URL="$VECDSL_VESPA_CONFIG_URL"
status=0
check=$(bash "$ROOT/vdbc-java/drivers/check.sh" mongodb vespa 2>&1) || status=$?
printf '%s\n' "$check" > "$WORK/java-drivers-mv-check.txt"
expect "vdbc-java/drivers/check.sh mongodb vespa exit status" "$status" 0
for vendor in mongodb vespa; do
	counts=$(grep -o "unit tests (java driver $vendor): [0-9]* passed, [0-9]* failed, [0-9]* skipped" <<< "$check" | head -n 1 \
		| sed 's/.*: \([0-9]*\) passed, \([0-9]*\) failed, \([0-9]*\) skipped/\1\/\2\/\3/')
	if [ "$vendor" = mongodb ]; then want="$JAVA_DRIVER_MONGODB_TESTS"; url="$mongodb_url"; else want="$JAVA_DRIVER_VESPA_TESTS"; url="$vespa_url"; fi
	if [ -n "$url" ]; then
		# with a server, the server cases run too: the skipped ones are counted as passed
		want=$(awk -F/ '{print $1 + $3 "/" $2 "/0"}' <<< "$want")
	fi
	expect "java driver $vendor unit tests (passed/failed/skipped)" "$counts" "$want"
done

if [ -n "$mongodb_url$vespa_url" ]; then
	status=0
	# tcklib/servers.py resets MongoDB with pymongo and Vespa with the runtime of the Python Vespa driver
	# (vecdsl_vespa_runtime, standard library only), installed without its dependencies
	"$PYTHON" -m pip install -q "pymongo==4.20.0" > "$WORK/java-drivers-mv-pip.txt" 2>&1 || status=$?
	expect "pip install pymongo (tcklib/servers.py) exit status" "$status" 0
	status=0
	"$PYTHON" -m pip install -q --no-deps "$(native "$ROOT/vdbc-python/drivers/vespa")" >> "$WORK/java-drivers-mv-pip.txt" 2>&1 || status=$?
	expect "pip install vdbc-python/drivers/vespa (vecdsl_vespa_runtime for tcklib/servers.py) exit status" "$status" 0
	export VECDSL_TCK_PYTHON="$PYTHON"
	old="$ROOT/vdbc-java/drivers/target/old-sdk"
	mkdir -p "$old"
	mvn -q -B dependency:copy -Dartifact="$old_sdk" -DoutputDirectory="$(native "$old")" > /dev/null 2>&1 || true
	export VECDSL_TCK_OLD_SDK="$(native "$old")"
fi
for vendor in mongodb vespa; do
	if [ "$vendor" = mongodb ]; then url="$mongodb_url"; want="$JAVA_DRIVER_MONGODB_TCK"; else url="$vespa_url"; want="$JAVA_DRIVER_VESPA_TCK"; fi
	if [ -z "$url" ]; then
		echo "skipped: TCK Execute $vendor with the Java adapter (Tier 2: release time, set VECDSL_TCK_${vendor^^}_URL)"
		continue
	fi
	# the adapter as a java command (a "bash" word would find Windows' System32 bash.exe before Git's), its class path
	# in CLASSPATH: run_tck.py splits the --adapter line into words, so a checkout path with a space would break it
	classpath=$(cd "$ROOT" && bash vdbc-java/tck/adapter.sh "$vendor" --classpath | tail -n 1)
	status=0
	tck=$(cd "$ROOT" && CLASSPATH="$classpath" "$PYTHON" vdbc-tck/run_tck.py --host java \
		--adapter "java --add-opens=java.base/java.nio=ALL-UNNAMED org.ftn.vecdsl.vdbc.tck.Adapter" \
		--level execute --target "$vendor" --url "$url" --out "$(native "$WORK/tck-java-$vendor")" 2>&1) || status=$?
	printf '%s\n' "$tck" > "$WORK/java-tck-$vendor.txt"
	expect "TCK Execute $vendor with the Java adapter exit status" "$status" 0
	expect "TCK Execute $vendor with the Java adapter" "$(grep -o '^[0-9]* checks, [0-9]* cases: .* skipped' <<< "$tck")" "$want"
done

finish
