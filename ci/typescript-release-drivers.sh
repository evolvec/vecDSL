#!/usr/bin/env bash
# The TypeScript drivers for the heavy server targets: @vecdsl/driver-milvus and
# @vecdsl/driver-elasticsearch, Tier 2 ("TCK verified per release", SPEC 4), as the Python drivers of the same vendors:
# ci.yml runs no Milvus or Elasticsearch service container (the Python job "drivers" says "no vendor server"), so this
# script is not a job of ci.yml or a step of run_all.sh. It runs at release time and by hand against the
# servers of the generated compose files (Milvus standalone with etcd and MinIO, gRPC 19530; Elasticsearch on
# 127.0.0.1:9200 with user elastic). ci/typescript-drivers.sh builds, unit-tests (offline) and packs both drivers on
# every push like the others; this script runs what needs the servers: each driver's unit tests with its server
# (VECDSL_TEST_MILVUS_URL, VECDSL_TEST_ELASTICSEARCH_URL), and the VDBC TCK at level Execute with the TypeScript adapter
# and the unchanged runner, one run per driver. The adapter resets a server between cases with tcklib/servers.py
# (vdbc-typescript/tck/server_reset.py), so the script makes a venv with the two vendor SDKs servers.py uses.
# Needs Node 22.13 or later with npm, Python 3.11+, Java 21, the jar of build-cli (or VECDSL_CLI_JAR), network access to
# the npm registry and PyPI, and the servers:
#   CI_MILVUS_URL          default vecdsl:milvus:http://localhost:19530 (token in VECDSL_MILVUS_TOKEN, unset: none)
#   CI_ELASTICSEARCH_URL   default vecdsl:elasticsearch:http://127.0.0.1:9200, password of user elastic in
#                          VECDSL_ELASTICSEARCH_PASSWORD (or VECDSL_ELASTICSEARCH_API_KEY)
# CI_VENDORS (default "milvus elasticsearch") picks the drivers. Without a reachable server its checks are skipped with
# a line saying so, unless CI_REQUIRE_SERVERS=1, where an unreachable server fails the script.
# shellcheck source=lib.sh
source "$(dirname "$0")/lib.sh"

export VECDSL_CLI_JAR="${VECDSL_CLI_JAR:-$(native "$ROOT/vecdsl-cli/target/vecdsl-cli.jar")}"
export MSYS_NO_PATHCONV=1
MILVUS_URL=${CI_MILVUS_URL:-vecdsl:milvus:http://localhost:19530}
ELASTICSEARCH_URL=${CI_ELASTICSEARCH_URL:-vecdsl:elasticsearch:http://127.0.0.1:9200}
core="$ROOT/vdbc-typescript/core"
drivers="$ROOT/vdbc-typescript/drivers"

expect "node version 22 or later" "$(node -p 'Number(process.versions.node.split(".")[0]) >= 22')" "true"

# the servers answer: a TCP connection to the port of the URL (19530 for Milvus, 9200 for Elasticsearch by default)
reachable() {
	node -e '
const part = process.argv[1].split(":").slice(2).join(":");
const target = new URL(part);
const socket = require("node:net").connect({ host: target.hostname === "localhost" ? "127.0.0.1" : target.hostname,
  port: Number(target.port || process.argv[2]) });
socket.setTimeout(3000);
socket.on("connect", () => { socket.end(); process.exit(0); });
socket.on("timeout", () => process.exit(1));
socket.on("error", () => process.exit(1));
' "$1" "$2"
}
servers=()
for vendor in ${CI_VENDORS:-milvus elasticsearch}; do
	url=$MILVUS_URL; port=19530
	[ "$vendor" = elasticsearch ] && { url=$ELASTICSEARCH_URL; port=9200; }
	if reachable "$url" "$port"; then
		servers+=("$vendor")
	elif [ "${CI_REQUIRE_SERVERS:-0}" = 1 ]; then
		expect "the $vendor server answers at $url" "no" "yes"
	else
		echo "skip  the $vendor server at $url does not answer: its checks are skipped (start it, or set AV_${vendor^^}_URL)"
	fi
done
if [ "${#servers[@]}" -eq 0 ]; then
	finish
	exit 0
fi

status=0
(cd "$core" && npm ci --no-audit --no-fund --silent && node node_modules/typescript/bin/tsc -p tsconfig.json) || status=$?
expect "typescript release drivers: core npm ci and tsc exit status" "$status" 0

# the reset of a server between cases runs tcklib/servers.py with these SDKs (the ranges of the Python drivers' pins)
venv="$WORK/typescript-release-drivers-venv"
status=0
"$PYTHON" -m venv "$(native "$venv")" && reset_python="$venv/bin/python" && { [ -x "$reset_python" ] || reset_python="$venv/Scripts/python.exe"; } &&
	"$reset_python" -m pip install -q --disable-pip-version-check "pymilvus>=3.0.2,<3.1" "elasticsearch>=9.5.1,<9.6" || status=$?
expect "typescript release drivers: the reset venv (pymilvus, elasticsearch) exit status" "$status" 0
export VECDSL_TCK_PYTHON="$(native "$reset_python")"

for vendor in "${servers[@]}"; do
	folder="$drivers/$vendor"
	upper=${vendor^^}
	url=$MILVUS_URL; [ "$vendor" = elasticsearch ] && url=$ELASTICSEARCH_URL
	status=0
	(cd "$folder" && npm ci --no-audit --no-fund --silent && node ../tools/build_runtime.mjs > /dev/null &&
		node node_modules/typescript/bin/tsc -p tsconfig.json && node node_modules/typescript/bin/tsc -p tsconfig.test.json) || status=$?
	expect "typescript driver $vendor npm ci and tsc --strict exit status" "$status" 0
	status=0
	(cd "$folder" && env "VECDSL_TEST_${upper}_URL=${url#vecdsl:$vendor:}" node --test --test-reporter=tap "build/test/**/*.test.js" \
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
	[ "$status" -eq 0 ] || tck_failures "$WORK/tck-typescript-$vendor"
	expect "typescript driver $vendor TCK Execute exit status" "$status" 0
	want_tck="TS_DRIVER_${upper}_TCK"
	expect "typescript driver $vendor TCK Execute" "$(grep -o '^[0-9]* checks, [0-9]* cases: .* skipped' <<< "$tck")" "${!want_tck}"
done

finish
