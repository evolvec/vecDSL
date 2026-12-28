#!/usr/bin/env bash
# Job "typescript-server-drivers": the TypeScript drivers for server targets: @vecdsl/driver-qdrant and
# @vecdsl/driver-pgvector, Tier 1 (light servers), TCK-gated on every push. CI runs a Qdrant 1.20.0 server and
# PostgreSQL 18 with pgvector 0.8.7 as service containers (.github/workflows/ci.yml); the job ci/typescript-drivers.sh
# builds, tests (offline) and packs every driver already, this one runs what needs the servers: each driver's unit tests
# with its server (VECDSL_TEST_QDRANT_URL, VECDSL_TEST_PGVECTOR_URL), and the VDBC TCK at level Execute with the
# TypeScript adapter and the unchanged runner against each server, one run per driver. The adapter resets a server
# between cases with vdbc-tck/tcklib/servers.py (vdbc-typescript/tck/server_reset.py), so the job makes a venv with the
# two vendor SDKs servers.py uses. Needs Node 22.13 or later with npm, Python 3.11+, Java 21, the jar of build-cli (or
# VECDSL_CLI_JAR), network access to the npm registry and PyPI, and the two servers:
#   CI_QDRANT_URL      default vecdsl:qdrant:http://localhost:6333, key in VECDSL_QDRANT_API_KEY (default vecdsl-local-key)
#   CI_PGVECTOR_URL    default vecdsl:pgvector:postgresql://postgres@localhost:5432/vecdsl, password in VECDSL_PGVECTOR_PASSWORD
#   CI_CHROMA_URL      default vecdsl:chroma:http://localhost:8000 (Chroma 1.5.9, no authentication)
#   CI_WEAVIATE_URL    default vecdsl:weaviate:http://localhost:8080 (Weaviate 1.40.4, gRPC on 50051 or
#                      VECDSL_WEAVIATE_GRPC_PORT)
# Without a reachable server the job's checks of that server are skipped with a line saying so, unless
# CI_REQUIRE_SERVERS=1 (set in ci.yml), where an unreachable server fails the job.
# shellcheck source=lib.sh
source "$(dirname "$0")/lib.sh"

export VECDSL_CLI_JAR="${VECDSL_CLI_JAR:-$(native "$ROOT/vecdsl-cli/target/vecdsl-cli.jar")}"
export MSYS_NO_PATHCONV=1
export VECDSL_QDRANT_API_KEY="${VECDSL_QDRANT_API_KEY:-vecdsl-local-key}"
QDRANT_URL=${CI_QDRANT_URL:-vecdsl:qdrant:http://localhost:6333}
PGVECTOR_URL=${CI_PGVECTOR_URL:-vecdsl:pgvector:postgresql://postgres@localhost:5432/vecdsl}
# The Chroma and Weaviate servers
CHROMA_URL=${CI_CHROMA_URL:-vecdsl:chroma:http://localhost:8000}
WEAVIATE_URL=${CI_WEAVIATE_URL:-vecdsl:weaviate:http://localhost:8080}
core="$ROOT/vdbc-typescript/core"
drivers="$ROOT/vdbc-typescript/drivers"

expect "node version 22 or later" "$(node -p 'Number(process.versions.node.split(".")[0]) >= 22')" "true"

# the servers answer (Qdrant: GET /readyz; PostgreSQL: a TCP connection to its port)
reachable() {
	local url=$1
	node -e '
const part = process.argv[1].split(":").slice(2).join(":");
const target = new URL(part);
const net = require("node:net");
const socket = net.connect({ host: target.hostname === "localhost" ? "127.0.0.1" : target.hostname, port: Number(target.port || (target.protocol.startsWith("postgres") ? 5432 : 6333)) });
socket.setTimeout(3000);
socket.on("connect", () => { socket.end(); process.exit(0); });
socket.on("timeout", () => process.exit(1));
socket.on("error", () => process.exit(1));
' "$url"
}
servers=()
for pair in "qdrant $QDRANT_URL" "pgvector $PGVECTOR_URL"; do
	read -r vendor url <<< "$pair"
	if reachable "$url"; then
		servers+=("$vendor")
	elif [ "${CI_REQUIRE_SERVERS:-0}" = 1 ]; then
		expect "the $vendor server answers at $url" "no" "yes"
	else
		echo "skip  the $vendor server at $url does not answer: its checks are skipped (start it, or set AN_${vendor^^}_URL)"
	fi
done
# The Chroma and Weaviate servers answer (a TCP connection to the HTTP port)
for pair in "chroma $CHROMA_URL" "weaviate $WEAVIATE_URL"; do
	read -r vendor url <<< "$pair"
	if reachable "$url"; then
		servers+=("$vendor")
	elif [ "${CI_REQUIRE_SERVERS:-0}" = 1 ]; then
		expect "the $vendor server answers at $url" "no" "yes"
	else
		echo "skip  the $vendor server at $url does not answer: its checks are skipped (start it, or set AT_${vendor^^}_URL)"
	fi
done
if [ "${#servers[@]}" -eq 0 ]; then
	finish
	exit 0
fi

status=0
(cd "$core" && npm ci --no-audit --no-fund --silent && node node_modules/typescript/bin/tsc -p tsconfig.json) || status=$?
expect "typescript server drivers: core npm ci and tsc exit status" "$status" 0

# the reset of a server between cases runs tcklib/servers.py with these SDKs (the versions of the Python drivers' pins)
venv="$WORK/typescript-server-drivers-venv"
status=0
"$PYTHON" -m venv "$(native "$venv")" && reset_python="$venv/bin/python" && { [ -x "$reset_python" ] || reset_python="$venv/Scripts/python.exe"; } &&
	"$reset_python" -m pip install -q --disable-pip-version-check "qdrant-client>=1.20.0,<1.21" "psycopg[binary]>=3.3.8,<3.4" || status=$?
expect "typescript server drivers: the reset venv (qdrant-client, psycopg) exit status" "$status" 0
export VECDSL_TCK_PYTHON="$(native "$reset_python")"
# servers.py resets Chroma and Weaviate with the Python drivers' SDK pins
if [[ " ${servers[*]} " == *" chroma "* || " ${servers[*]} " == *" weaviate "* ]]; then
	status=0
	"$reset_python" -m pip install -q --disable-pip-version-check "chromadb-client>=1.5.9,<1.6" "weaviate-client>=4.24.1,<4.25" ||
		status=$?
	expect "typescript server drivers: the reset venv (chromadb-client, weaviate-client) exit status" "$status" 0
fi

for vendor in "${servers[@]}"; do
	folder="$drivers/$vendor"
	upper=${vendor^^}
	url=$QDRANT_URL; [ "$vendor" = pgvector ] && url=$PGVECTOR_URL
	[ "$vendor" = chroma ] && url=$CHROMA_URL; [ "$vendor" = weaviate ] && url=$WEAVIATE_URL
	status=0
	(cd "$folder" && npm ci --no-audit --no-fund --silent && node ../tools/build_runtime.mjs > /dev/null &&
		node node_modules/typescript/bin/tsc -p tsconfig.json && node node_modules/typescript/bin/tsc -p tsconfig.test.json) || status=$?
	expect "typescript driver $vendor npm ci and tsc --strict exit status" "$status" 0
	status=0
	(cd "$folder" && env "VECDSL_TEST_${upper}_URL=${url#vecdsl:$vendor:}" node --test --test-reporter=tap "build/test/**/*.test.js" \
		> "$WORK/typescript-server-driver-$vendor-tests.tap" 2>&1) || status=$?
	expect "typescript driver $vendor unit tests with the server exit status" "$status" 0
	pass=$(sed -n 's/^# pass \([0-9]*\)$/\1/p' "$WORK/typescript-server-driver-$vendor-tests.tap" | tail -n 1)
	fail=$(sed -n 's/^# fail \([0-9]*\)$/\1/p' "$WORK/typescript-server-driver-$vendor-tests.tap" | tail -n 1)
	skipped=$(sed -n 's/^# skipped \([0-9]*\)$/\1/p' "$WORK/typescript-server-driver-$vendor-tests.tap" | tail -n 1)
	want_tests="TS_DRIVER_${upper}_TESTS"
	expect "typescript driver $vendor unit tests with the server" "${pass:-0}/${fail:-?}/${skipped:-0}" "${!want_tests}"
	status=0
	tck=$(cd "$ROOT" && "$PYTHON" vdbc-tck/run_tck.py --host typescript --adapter "node vdbc-typescript/tck/adapter.mjs" \
		--level execute --target "$vendor" --url "$url" --out "$(native "$WORK/tck-typescript-$vendor")" 2>&1) || status=$?
	printf '%s\n' "$tck" > "$WORK/typescript-driver-$vendor-tck.txt"
	[ "$status" -eq 0 ] || tck_failures "$WORK/tck-typescript-$vendor"
	expect "typescript driver $vendor TCK Execute exit status" "$status" 0
	want_tck="TS_DRIVER_${upper}_TCK"
	expect "typescript driver $vendor TCK Execute" "$(grep -o '^[0-9]* checks, [0-9]* cases: .* skipped' <<< "$tck")" "${!want_tck}"
done

finish
