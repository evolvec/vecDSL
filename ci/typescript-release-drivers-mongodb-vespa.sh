#!/usr/bin/env bash
# The TypeScript drivers for MongoDB and Vespa: @vecdsl/driver-mongodb and @vecdsl/driver-vespa, Tier 2
# ("TCK verified per release", SPEC 4), as the Python drivers of the same vendors: ci.yml runs no MongoDB Atlas Local or
# Vespa service container (the Python job "drivers" runs their unit tests on fakes, no vendor server), so this script is
# not a job of ci.yml or a step of run_all.sh. It runs at release time and by hand against the servers of
# the generated compose files: mongodb/mongodb-atlas-local:9.0.4 on 127.0.0.1:27017 (mongod and mongot, the root user
# from VECDSL_MONGODB_USER and VECDSL_MONGODB_PASSWORD) and vespaengine/vespa:8.781.11 (query and document API on
# 127.0.0.1:8090, config server on 127.0.0.1:19071). ci/typescript-drivers.sh builds, unit-tests (offline) and packs both
# drivers on every push like the others; this script runs what needs the servers: each driver's unit tests with its
# server (VECDSL_TEST_MONGODB_URL, VECDSL_TEST_VESPA_URL and VECDSL_TEST_VESPA_CONFIG_URL), and the VDBC TCK at level
# Execute with the TypeScript adapter and the unchanged runner, one run per driver. The adapter resets a server between
# cases with tcklib/servers.py (vdbc-typescript/tck/server_reset.py), so the script makes a venv with pymongo and, for
# Vespa's reset (servers.py imports vecdsl_vespa_runtime), the repository's Python core and Vespa driver. It is a script of its own, not an edit of typescript-release-drivers.sh,
# because the vendor loop there names its two vendors on shared lines.
# Needs Node 22.13 or later with npm, Python 3.11+, Java 21, the jar of build-cli (or VECDSL_CLI_JAR), network access to
# the npm registry and PyPI, and the servers:
#   CI_MONGODB_URL   default vecdsl:mongodb:mongodb://127.0.0.1:27017/?directConnection=true (user and password in
#                    VECDSL_MONGODB_USER and VECDSL_MONGODB_PASSWORD, unset: none)
#   CI_VESPA_URL     default vecdsl:vespa:http://127.0.0.1:8090 (config server in VECDSL_VESPA_CONFIG_URL, default the
#                    URL's host with port 19071; a bearer token in VECDSL_VESPA_TOKEN, unset: none)
# CI_VENDORS (default "mongodb vespa") picks the drivers. A server is reachable when its port answers (MongoDB: the URL's
# port; Vespa: the config server's, since the query port listens only once an application is deployed). Without a
# reachable server its checks are skipped with a line saying so, unless CI_REQUIRE_SERVERS=1, where an unreachable
# server fails the script.
# shellcheck source=lib.sh
source "$(dirname "$0")/lib.sh"

export VECDSL_CLI_JAR="${VECDSL_CLI_JAR:-$(native "$ROOT/vecdsl-cli/target/vecdsl-cli.jar")}"
export MSYS_NO_PATHCONV=1
MONGODB_URL=${CI_MONGODB_URL:-vecdsl:mongodb:mongodb://127.0.0.1:27017/?directConnection=true}
VESPA_URL=${CI_VESPA_URL:-vecdsl:vespa:http://127.0.0.1:8090}
core="$ROOT/vdbc-typescript/core"
drivers="$ROOT/vdbc-typescript/drivers"

expect "node version 22 or later" "$(node -p 'Number(process.versions.node.split(".")[0]) >= 22')" "true"

# the address a vendor is reachable at: MongoDB's URL, Vespa's config server (VECDSL_VESPA_CONFIG_URL, else port 19071)
probe_url() {
	if [ "$1" = vespa ]; then
		node -e '
const part = process.argv[1].split(":").slice(2).join(":");
const given = process.env.VECDSL_VESPA_CONFIG_URL;
const url = new URL(given || part);
console.log(`${url.hostname}:${given ? (url.port || (url.protocol === "https:" ? 443 : 80)) : 19071}`);
' "$2"
	else
		node -e '
const part = process.argv[1].split(":").slice(2).join(":").replace(/^mongodb:\/\//, "http://");
const url = new URL(part.split("?")[0].split(",")[0]);
console.log(`${url.hostname}:${url.port || 27017}`);
' "$2"
	fi
}
# a TCP connection to <host>:<port>
reachable() {
	node -e '
const [host, port] = [process.argv[1].replace(/:\d+$/, ""), Number(process.argv[1].split(":").pop())];
const socket = require("node:net").connect({ host: host === "localhost" ? "127.0.0.1" : host.replace(/^\[|\]$/g, ""), port });
socket.setTimeout(3000);
socket.on("connect", () => { socket.end(); process.exit(0); });
socket.on("timeout", () => process.exit(1));
socket.on("error", () => process.exit(1));
' "$1"
}
servers=()
for vendor in ${CI_VENDORS:-mongodb vespa}; do
	url=$MONGODB_URL
	[ "$vendor" = vespa ] && url=$VESPA_URL
	address=$(probe_url "$vendor" "$url")
	if reachable "$address"; then
		servers+=("$vendor")
	elif [ "${CI_REQUIRE_SERVERS:-0}" = 1 ]; then
		expect "the $vendor server answers at $address" "no" "yes"
	else
		echo "skip  the $vendor server at $address does not answer: its checks are skipped (start it, or set AZ_${vendor^^}_URL)"
	fi
done
if [ "${#servers[@]}" -eq 0 ]; then
	finish
	exit 0
fi

status=0
(cd "$core" && npm ci --no-audit --no-fund --silent && node node_modules/typescript/bin/tsc -p tsconfig.json) || status=$?
expect "typescript release drivers mongodb vespa: core npm ci and tsc exit status" "$status" 0

# the reset of a server between cases runs tcklib/servers.py with pymongo (the range of the Python driver's pin); a
# Windows path for the venv, since MSYS_NO_PATHCONV=1 hands the argument to Windows Python unchanged
venv="$WORK/typescript-release-drivers-mongodb-vespa-venv"
status=0
"$PYTHON" -m venv "$(native "$venv")" && reset_python="$venv/bin/python" && { [ -x "$reset_python" ] || reset_python="$venv/Scripts/python.exe"; } &&
	"$reset_python" -m pip install -q --disable-pip-version-check "pymongo>=4.20.0,<4.21" \
		"$(native "$ROOT/vdbc-python/core")" "$(native "$ROOT/vdbc-python/drivers/vespa")" || status=$?
expect "typescript release drivers mongodb vespa: the reset venv (pymongo) exit status" "$status" 0
export VECDSL_TCK_PYTHON="$(native "$reset_python")"

for vendor in "${servers[@]}"; do
	folder="$drivers/$vendor"
	upper=${vendor^^}
	url=$MONGODB_URL; [ "$vendor" = vespa ] && url=$VESPA_URL
	status=0
	(cd "$folder" && npm ci --no-audit --no-fund --silent && node ../tools/build_runtime.mjs > /dev/null &&
		node node_modules/typescript/bin/tsc -p tsconfig.json && node node_modules/typescript/bin/tsc -p tsconfig.test.json) || status=$?
	expect "typescript driver $vendor npm ci and tsc --strict exit status" "$status" 0
	status=0
	server_env=("VECDSL_TEST_${upper}_URL=${url#vecdsl:$vendor:}")
	[ "$vendor" = vespa ] && [ -n "${VECDSL_VESPA_CONFIG_URL:-}" ] && server_env+=("VECDSL_TEST_VESPA_CONFIG_URL=$VECDSL_VESPA_CONFIG_URL")
	(cd "$folder" && env "${server_env[@]}" node --test --test-reporter=tap "build/test/**/*.test.js" \
		> "$WORK/typescript-release-driver-$vendor-tests.tap" 2>&1) || status=$?
	expect "typescript driver $vendor unit tests with the server exit status" "$status" 0
	pass=$(sed -n 's/^# pass \([0-9]*\)$/\1/p' "$WORK/typescript-release-driver-$vendor-tests.tap" | tail -n 1)
	fail=$(sed -n 's/^# fail \([0-9]*\)$/\1/p' "$WORK/typescript-release-driver-$vendor-tests.tap" | tail -n 1)
	skipped=$(sed -n 's/^# skipped \([0-9]*\)$/\1/p' "$WORK/typescript-release-driver-$vendor-tests.tap" | tail -n 1)
	want_tests="TS_DRIVER_${upper}_TESTS"
	expect "typescript driver $vendor unit tests with the server" "${pass:-0}/${fail:-?}/${skipped:-0}" "${!want_tests}"
	status=0
	tck=$(cd "$ROOT" && "$PYTHON" vdbc-tck/run_tck.py --host typescript --adapter "node vdbc-typescript/tck/adapter.mjs" \
		--level execute --target "$vendor" --url "$url" --out "$(native "$WORK/tck-typescript-$vendor")" 2>&1) || status=$?
	printf '%s\n' "$tck" > "$WORK/typescript-release-driver-$vendor-tck.txt"
	expect "typescript driver $vendor TCK Execute exit status" "$status" 0
	want_tck="TS_DRIVER_${upper}_TCK"
	expect "typescript driver $vendor TCK Execute" "$(grep -o '^[0-9]* checks, [0-9]* cases: .* skipped' <<< "$tck")" "${!want_tck}"
done

finish
