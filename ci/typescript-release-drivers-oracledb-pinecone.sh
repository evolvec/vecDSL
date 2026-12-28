#!/usr/bin/env bash
# The TypeScript drivers for Oracle and Pinecone: @vecdsl/driver-oracledb and @vecdsl/driver-pinecone, Tier 2
# ("TCK verified per release", SPEC 4), as the Python drivers of the same vendors: ci.yml runs no Oracle Database Free
# service container and holds no Pinecone key (the Python job "drivers" runs their unit tests on fakes), so this script is
# not a job of ci.yml or a step of run_all.sh. ci/typescript-drivers.sh builds, unit-tests (offline: Oracle on a fake
# connection, Pinecone on the Python driver's stub) and packs both drivers on every push like the others; this script runs
# at release time and by hand what needs a server:
#   oracledb  the driver's unit tests with the server (VECDSL_TEST_ORACLEDB_URL) between an inventory and a reset of the
#             user's schema by tcklib/servers.py, and the VDBC TCK at level Execute with the TypeScript adapter and the
#             unchanged runner, against container-registry.oracle.com/database/free:23.26.3.0 (the generated compose file:
#             FREEPDB1 on 127.0.0.1:1521, user VECDSL, the password in VECDSL_ORACLEDB_PASSWORD)
#   pinecone  the driver's unit tests with the Prism API mock of API 2026-07 (VECDSL_TEST_PINECONE_MOCK: every request of
#             pinecone_demo checked against the OpenAPI specification). The TCK on a Pinecone project is not run here: it
#             needs an API key (a secret CI does not hold) and spends the project's read and write units; the session
#             run by hand once per release on a Starter project without T-EXEC-4, T-EXEC-6, T-CAP-4 and T-EXEC-8 (the
#             100000-row cases), and TS_DRIVER_PINECONE_TCK records that run.
# The adapter resets a server between cases with tcklib/servers.py (vdbc-tck/tcklib, run by
# vdbc-typescript/tck/server_reset.py), so the script makes a venv with python-oracledb (the range of the Python driver's
# pin). It is a script of its own, not an edit of typescript-release-drivers-mongodb-vespa.sh, because the
# vendor loop there names its two vendors on shared lines.
# Needs Node 22.13 or later with npm, Python 3.11+, Java 21, the jar of build-cli (or VECDSL_CLI_JAR), network access to
# the npm registry and PyPI, and:
#   CI_ORACLEDB_URL   default vecdsl:oracledb:127.0.0.1:1521/FREEPDB1 (user VECDSL_ORACLEDB_USER, default VECDSL; password
#                     VECDSL_ORACLEDB_PASSWORD)
#   CI_PINECONE_MOCK  <control>,<data>: the two Prism mocks of the generated compose file (for example
#                     http://127.0.0.1:4010,http://127.0.0.1:4011); unset: the Pinecone checks are skipped
# CI_VENDORS (default "oracledb pinecone") picks the drivers. A server is reachable when its port answers (Oracle: the
# URL's port; Pinecone: the mock's control port). Without a reachable server its checks are skipped with a line saying
# so, unless CI_REQUIRE_SERVERS=1, where an unreachable server fails the script.
# shellcheck source=lib.sh
source "$(dirname "$0")/lib.sh"

export VECDSL_CLI_JAR="${VECDSL_CLI_JAR:-$(native "$ROOT/vecdsl-cli/target/vecdsl-cli.jar")}"
export MSYS_NO_PATHCONV=1
ORACLEDB_URL=${CI_ORACLEDB_URL:-vecdsl:oracledb:127.0.0.1:1521/FREEPDB1}
PINECONE_MOCK=${CI_PINECONE_MOCK:-}
core="$ROOT/vdbc-typescript/core"
drivers="$ROOT/vdbc-typescript/drivers"

expect "node version 22 or later" "$(node -p 'Number(process.versions.node.split(".")[0]) >= 22')" "true"

# the address a vendor is reachable at: Oracle's host and port, the Pinecone mock's control plane
probe_url() {
	if [ "$1" = oracledb ]; then
		node -e '
const part = process.argv[1].split(":").slice(2).join(":");
const found = /^(\[[^\]]+\]|[^:/]+):(\d+)\//.exec(part);
console.log(found ? `${found[1]}:${found[2]}` : "127.0.0.1:1521");
' "$2"
	else
		node -e '
const url = new URL(process.argv[1].split(",")[0]);
console.log(`${url.hostname}:${url.port || (url.protocol === "https:" ? 443 : 80)}`);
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
for vendor in ${CI_VENDORS:-oracledb pinecone}; do
	if [ "$vendor" = pinecone ] && [ -z "$PINECONE_MOCK" ]; then
		if [ "${CI_REQUIRE_SERVERS:-0}" = 1 ]; then
			expect "the Pinecone API mock is named (CI_PINECONE_MOCK)" "no" "yes"
		else
			echo "skip  no Pinecone API mock is named: its checks are skipped (start the two Prism mocks, set CI_PINECONE_MOCK=<control>,<data>)"
		fi
		continue
	fi
	url=$ORACLEDB_URL
	[ "$vendor" = pinecone ] && url=$PINECONE_MOCK
	address=$(probe_url "$vendor" "$url")
	if reachable "$address"; then
		servers+=("$vendor")
	elif [ "${CI_REQUIRE_SERVERS:-0}" = 1 ]; then
		expect "the $vendor server answers at $address" "no" "yes"
	else
		echo "skip  the $vendor server at $address does not answer: its checks are skipped (start it, or set BK_${vendor^^}_URL)"
	fi
done
if [ "${#servers[@]}" -eq 0 ]; then
	finish
	exit 0
fi

status=0
(cd "$core" && npm ci --no-audit --no-fund --silent && node node_modules/typescript/bin/tsc -p tsconfig.json) || status=$?
expect "typescript release drivers oracledb pinecone: core npm ci and tsc exit status" "$status" 0

reset_python=""
if [[ " ${servers[*]} " == *" oracledb "* ]]; then
	# the reset of the Oracle schema between cases runs tcklib/servers.py with python-oracledb (the range of the Python
	# driver's pin); a Windows path for the venv, since MSYS_NO_PATHCONV=1 hands the argument to Windows Python unchanged
	venv="$WORK/typescript-release-drivers-oracledb-pinecone-venv"
	status=0
	"$PYTHON" -m venv "$(native "$venv")" && reset_python="$venv/bin/python" && { [ -x "$reset_python" ] || reset_python="$venv/Scripts/python.exe"; } &&
		"$reset_python" -m pip install -q --disable-pip-version-check "oracledb>=26.1.0,<27" || status=$?
	expect "typescript release drivers oracledb pinecone: the reset venv (oracledb) exit status" "$status" 0
	export VECDSL_TCK_PYTHON="$(native "$reset_python")"
fi

for vendor in "${servers[@]}"; do
	folder="$drivers/$vendor"
	upper=${vendor^^}
	status=0
	(cd "$folder" && npm ci --no-audit --no-fund --silent && node ../tools/build_runtime.mjs > /dev/null &&
		node node_modules/typescript/bin/tsc -p tsconfig.json && node node_modules/typescript/bin/tsc -p tsconfig.test.json) || status=$?
	expect "typescript driver $vendor npm ci and tsc --strict exit status" "$status" 0
	status=0
	if [ "$vendor" = oracledb ]; then
		# the inventory before and the reset after go through vdbc-typescript/tck/server_reset.py (tcklib/servers.py), so the
		# unit tests with the server leave the schema as they found it (the demo may add an Oracle Text preference)
		before="$WORK/typescript-release-driver-oracledb-inventory.json"
		printf '{"op": "inventory", "url": "%s"}\n' "$ORACLEDB_URL" |
			"$reset_python" "$(native "$ROOT/vdbc-typescript/tck/server_reset.py")" > "$before" || status=$?
		expect "typescript driver oracledb: the inventory of the schema before the unit tests" \
			"$status $(node -p 'JSON.parse(require("fs").readFileSync(process.argv[1], "utf8")).ok' "$(native "$before")" 2>/dev/null)" "0 true"
		status=0
		(cd "$folder" && env "VECDSL_TEST_ORACLEDB_URL=${ORACLEDB_URL#vecdsl:oracledb:}" node --test --test-reporter=tap \
			"build/test/**/*.test.js" > "$WORK/typescript-release-driver-oracledb-tests.tap" 2>&1) || status=$?
		reset=$(node -e '
const before = JSON.parse(require("fs").readFileSync(process.argv[1], "utf8")).inventory;
console.log(JSON.stringify({ op: "reset", url: process.argv[2], before }));
' "$(native "$before")" "$ORACLEDB_URL" | "$reset_python" "$(native "$ROOT/vdbc-typescript/tck/server_reset.py")")
		expect "typescript driver oracledb: the reset of the schema after the unit tests" \
			"$(node -p 'JSON.parse(process.argv[1]).ok' "$reset" 2>/dev/null)" "true"
	else
		(cd "$folder" && env "VECDSL_TEST_PINECONE_MOCK=$PINECONE_MOCK" VECDSL_PINECONE_WAIT_SECONDS=0 node --test --test-reporter=tap \
			"build/test/**/*.test.js" > "$WORK/typescript-release-driver-pinecone-tests.tap" 2>&1) || status=$?
	fi
	expect "typescript driver $vendor unit tests with the server exit status" "$status" 0
	pass=$(sed -n 's/^# pass \([0-9]*\)$/\1/p' "$WORK/typescript-release-driver-$vendor-tests.tap" | tail -n 1)
	fail=$(sed -n 's/^# fail \([0-9]*\)$/\1/p' "$WORK/typescript-release-driver-$vendor-tests.tap" | tail -n 1)
	skipped=$(sed -n 's/^# skipped \([0-9]*\)$/\1/p' "$WORK/typescript-release-driver-$vendor-tests.tap" | tail -n 1)
	want_tests="TS_DRIVER_${upper}_TESTS"
	expect "typescript driver $vendor unit tests with the server" "${pass:-0}/${fail:-?}/${skipped:-0}" "${!want_tests}"
	[ "$vendor" = pinecone ] && continue  # the TCK on a Pinecone project is run by hand (see the head of this script)
	status=0
	tck=$(cd "$ROOT" && "$PYTHON" vdbc-tck/run_tck.py --host typescript --adapter "node vdbc-typescript/tck/adapter.mjs" \
		--level execute --target "$vendor" --url "$ORACLEDB_URL" --out "$(native "$WORK/tck-typescript-$vendor")" 2>&1) || status=$?
	printf '%s\n' "$tck" > "$WORK/typescript-release-driver-$vendor-tck.txt"
	expect "typescript driver $vendor TCK Execute exit status" "$status" 0
	want_tck="TS_DRIVER_${upper}_TCK"
	expect "typescript driver $vendor TCK Execute" "$(grep -o '^[0-9]* checks, [0-9]* cases: .* skipped' <<< "$tck")" "${!want_tck}"
done

finish
