#!/usr/bin/env bash
# Job "typescript-opensearch-redis": the TypeScript OpenSearch and Redis drivers: @vecdsl/driver-opensearch
# and @vecdsl/driver-redis, Tier 1 (light single servers), TCK-gated on every push. CI runs OpenSearch 3.9.0 and Redis
# Open Source 8.10.3 (with the Query Engine) as service containers with the settings of the generated compose files
# (.github/workflows/ci.yml); ci/typescript-drivers.sh builds, tests (offline) and packs both drivers already, this one runs
# what needs the servers: each driver's unit tests with its server (VECDSL_TEST_OPENSEARCH_URL, VECDSL_TEST_REDIS_URL), and
# the VDBC TCK at level Execute with the TypeScript adapter and the unchanged runner against each server, one run per
# driver. The adapter resets a server between cases with vdbc-tck/tcklib/servers.py (vdbc-typescript/tck/server_reset.py),
# so the job makes a venv with the two vendor SDKs servers.py uses (the Python drivers' pins). Needs Node 22.13 or later
# with npm, Python 3.11+, Java 21, the jar of build-cli (or VECDSL_CLI_JAR), network access to the npm registry and PyPI,
# and the two servers:
#   CI_OPENSEARCH_URL  default vecdsl:opensearch:http://localhost:9201 (the compose file's port), user admin or
#                      VECDSL_OPENSEARCH_USER, password in VECDSL_OPENSEARCH_PASSWORD
#   CI_REDIS_URL       default vecdsl:redis:redis://localhost:6379, password in VECDSL_REDIS_PASSWORD (requirepass), the
#                      append-only file on (WAITAOF)
#   CI_VENDORS         default "opensearch redis": the vendors to run
# Without a reachable server the job's checks of that server are skipped with a line saying so, unless
# CI_REQUIRE_SERVERS=1 (set in ci.yml), where an unreachable server fails the job. Every path handed to Windows Python or
# Node goes through `native`; the script fails, never prints "all checks passed", when a check
# fails (lib.sh's finish).
# shellcheck source=lib.sh
source "$(dirname "$0")/lib.sh"

export VECDSL_CLI_JAR="${VECDSL_CLI_JAR:-$(native "$ROOT/vecdsl-cli/target/vecdsl-cli.jar")}"
export MSYS_NO_PATHCONV=1
OPENSEARCH_URL=${CI_OPENSEARCH_URL:-vecdsl:opensearch:http://localhost:9201}
REDIS_URL=${CI_REDIS_URL:-vecdsl:redis:redis://localhost:6379}
VENDORS=${CI_VENDORS:-opensearch redis}
core="$ROOT/vdbc-typescript/core"
drivers="$ROOT/vdbc-typescript/drivers"

expect "node version 22 or later" "$(node -p 'Number(process.versions.node.split(".")[0]) >= 22')" "true"

# the servers answer (a TCP connection to the port of the URL)
reachable() {
	node -e '
const part = process.argv[1].split(":").slice(2).join(":");
const target = new URL(part);
const net = require("node:net");
const socket = net.connect({ host: target.hostname === "localhost" ? "127.0.0.1" : target.hostname,
  port: Number(target.port || (target.protocol.startsWith("redis") ? 6379 : 9200)) });
socket.setTimeout(3000);
socket.on("connect", () => { socket.end(); process.exit(0); });
socket.on("timeout", () => process.exit(1));
socket.on("error", () => process.exit(1));
' "$1"
}
url_of() {
	if [ "$1" = opensearch ]; then printf '%s\n' "$OPENSEARCH_URL"; else printf '%s\n' "$REDIS_URL"; fi
}
servers=()
for vendor in $VENDORS; do
	url=$(url_of "$vendor")
	if reachable "$url"; then
		servers+=("$vendor")
	elif [ "${CI_REQUIRE_SERVERS:-0}" = 1 ]; then
		expect "the $vendor server answers at $url" "no" "yes"
	else
		echo "skip  the $vendor server at $url does not answer: its checks are skipped (start it, or set AX_${vendor^^}_URL)"
	fi
done
if [ "${#servers[@]}" -eq 0 ]; then
	finish
	exit 0
fi

status=0
(cd "$core" && npm ci --no-audit --no-fund --silent && node node_modules/typescript/bin/tsc -p tsconfig.json) || status=$?
expect "typescript opensearch redis: core npm ci and tsc exit status" "$status" 0

# the reset of a server between cases runs tcklib/servers.py with these SDKs (the versions of the Python drivers' pins)
venv="$WORK/typescript-opensearch-redis-venv"
status=0
"$PYTHON" -m venv "$(native "$venv")" && reset_python="$venv/bin/python" && { [ -x "$reset_python" ] || reset_python="$venv/Scripts/python.exe"; } &&
	"$reset_python" -m pip install -q --disable-pip-version-check "opensearch-py>=3.2.0,<3.3" "redis>=8.1.0,<8.2" || status=$?
expect "typescript opensearch redis: the reset venv (opensearch-py, redis) exit status" "$status" 0
export VECDSL_TCK_PYTHON="$(native "$reset_python")"

# Settings that follow the host. Neither decides a result here (OpenSearch 3.x creates one shard
# per index and the k-NN graph build uses one thread by default; Redis's search-workers is the size of the query thread
# pool, min(16, CPU count)); both are printed so that a difference between hosts is visible
"$reset_python" - "$OPENSEARCH_URL" "$REDIS_URL" "${servers[*]}" <<'PY' || true
import os, sys
from urllib.parse import urlsplit
os_url, redis_url, vendors = sys.argv[1].split(":", 2)[2], sys.argv[2].split(":", 2)[2], sys.argv[3].split()
if "opensearch" in vendors:
    from opensearchpy import OpenSearch
    auth = (os.environ.get("VECDSL_OPENSEARCH_USER") or "admin", os.environ["VECDSL_OPENSEARCH_PASSWORD"]) if os.environ.get("VECDSL_OPENSEARCH_PASSWORD") else None
    client = OpenSearch(hosts=[os_url], http_auth=auth)
    nodes = client.nodes.info(metric="os")["nodes"]
    for node in nodes.values():
        print(f"info  opensearch host settings: version {client.info()['version']['number']}, allocated_processors {node['os'].get('allocated_processors')}, available_processors {node['os'].get('available_processors')}")
if "redis" in vendors:
    import redis
    endpoint = urlsplit(redis_url)
    client = redis.Redis(host=endpoint.hostname or "127.0.0.1", port=endpoint.port or 6379, password=os.environ.get("VECDSL_REDIS_PASSWORD"), decode_responses=True)
    workers = client.config_get("search-workers").get("search-workers")
    aof = client.config_get("appendonly").get("appendonly")
    modules = {m["name"]: m["ver"] for m in client.module_list()}
    print(f"info  redis host settings: version {client.info('server')['redis_version']}, search-workers {workers}, appendonly {aof}, modules {modules}")
PY

for vendor in "${servers[@]}"; do
	folder="$drivers/$vendor"
	upper=${vendor^^}
	url=$(url_of "$vendor")
	status=0
	(cd "$folder" && npm ci --no-audit --no-fund --silent && node ../tools/build_runtime.mjs > /dev/null &&
		node node_modules/typescript/bin/tsc -p tsconfig.json && node node_modules/typescript/bin/tsc -p tsconfig.test.json) || status=$?
	expect "typescript driver $vendor npm ci and tsc --strict exit status" "$status" 0
	status=0
	(cd "$folder" && env "VECDSL_TEST_${upper}_URL=${url#vecdsl:$vendor:}" node --test --test-reporter=tap "build/test/**/*.test.js" \
		> "$WORK/typescript-opensearch-redis-$vendor-tests.tap" 2>&1) || status=$?
	expect "typescript driver $vendor unit tests with the server exit status" "$status" 0
	pass=$(sed -n 's/^# pass \([0-9]*\)$/\1/p' "$WORK/typescript-opensearch-redis-$vendor-tests.tap" | tail -n 1)
	fail=$(sed -n 's/^# fail \([0-9]*\)$/\1/p' "$WORK/typescript-opensearch-redis-$vendor-tests.tap" | tail -n 1)
	skipped=$(sed -n 's/^# skipped \([0-9]*\)$/\1/p' "$WORK/typescript-opensearch-redis-$vendor-tests.tap" | tail -n 1)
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
