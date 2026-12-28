#!/usr/bin/env bash
# Job "typescript-drivers": the TypeScript vendor drivers of vdbc-typescript/drivers: @vecdsl/driver-duckdb
# and @vecdsl/driver-lancedb, Tier 1, TCK-gated on every push. The core is built first (its npm ci and tsc); then per
# driver npm ci, tsc --strict of the runtime (with the generated tsconfig's options), the driver and the tests, the unit
# tests with node:test against the toolchain, npm pack (nothing is published); sync_runtime.mjs --check (every shipped
# runtime equals the generator's rendering, and with --jar what vecdsl gen writes); and the VDBC TCK at level Execute
# with the TypeScript adapter and the unchanged runner, one run per driver on an embedded instance. Needs Node 22.13 or
# later with npm, Python 3.11+ for the runner, Java 21 and the jar of build-cli (or VECDSL_CLI_JAR), and network access
# to the npm registry and to extensions.duckdb.org (DuckDB INSTALLs vss and fts once; set VECDSL_DUCKDB_EXTENSIONS to a
# folder that holds them to run offline).
# shellcheck source=lib.sh
source "$(dirname "$0")/lib.sh"

export VECDSL_CLI_JAR="${VECDSL_CLI_JAR:-$(native "$ROOT/vecdsl-cli/target/vecdsl-cli.jar")}"
export MSYS_NO_PATHCONV=1
core="$ROOT/vdbc-typescript/core"
drivers="$ROOT/vdbc-typescript/drivers"

expect "node version 22 or later" "$(node -p 'Number(process.versions.node.split(".")[0]) >= 22')" "true"

status=0
(cd "$core" && npm ci --no-audit --no-fund --silent && node node_modules/typescript/bin/tsc -p tsconfig.json) || status=$?
expect "typescript drivers: core npm ci and tsc exit status" "$status" 0

# The Milvus and Elasticsearch drivers are built,
# unit-tested offline and packed here on every push like the others; their server tests and TCK run per release
# (Tier 2, ci/typescript-release-drivers.sh)
for d in milvus elasticsearch; do
	case " $TS_DRIVERS " in *" $d "*) ;; *) unit="TS_DRIVER_${d^^}_UNIT"; TS_DRIVERS="$TS_DRIVERS $d"; TS_DRIVER_TESTS="$TS_DRIVER_TESTS $d=${!unit}" ;; esac
done
# The MongoDB and Vespa drivers are built, unit-tested
# offline and packed here on every push like the others; their server tests and TCK run per release (Tier 2,
# ci/typescript-release-drivers-mongodb-vespa.sh). A driver may pack another number of files than
# TS_DRIVER_PACK_FILES (TS_DRIVER_<VENDOR>_PACK_FILES: MongoDB ships the shared result-shape module too)
for d in mongodb vespa; do
	case " $TS_DRIVERS " in *" $d "*) ;; *) unit="TS_DRIVER_${d^^}_UNIT"; TS_DRIVERS="$TS_DRIVERS $d"; TS_DRIVER_TESTS="$TS_DRIVER_TESTS $d=${!unit}" ;; esac
done
# The Oracle and Pinecone drivers are built, unit-tested
# offline (Oracle on a fake connection; Pinecone on the Python driver's stub, started with python3 or python) and
# packed here on every push like the others; their server tests and the Oracle TCK run per release (Tier 2,
# ci/typescript-release-drivers-oracledb-pinecone.sh), the TCK on a Pinecone project by hand only
for d in oracledb pinecone; do
	case " $TS_DRIVERS " in *" $d "*) ;; *) unit="TS_DRIVER_${d^^}_UNIT"; TS_DRIVERS="$TS_DRIVERS $d"; TS_DRIVER_TESTS="$TS_DRIVER_TESTS $d=${!unit}" ;; esac
done
TS_DRIVER_PACK_FILES_ALL=$TS_DRIVER_PACK_FILES
for d in $TS_DRIVERS; do
	folder="$drivers/$d"
	pack_key="TS_DRIVER_${d^^}_PACK_FILES"; TS_DRIVER_PACK_FILES=${!pack_key:-$TS_DRIVER_PACK_FILES_ALL}
	status=0
	(cd "$folder" && npm ci --no-audit --no-fund --silent) || status=$?
	expect "typescript driver $d npm ci exit status" "$status" 0
	status=0
	(cd "$folder" && node ../tools/build_runtime.mjs > /dev/null && node node_modules/typescript/bin/tsc -p tsconfig.json &&
		node node_modules/typescript/bin/tsc -p tsconfig.test.json) || status=$?
	expect "typescript driver $d tsc --strict (runtime, package, tests) exit status" "$status" 0
	status=0
	(cd "$folder" && node --test --test-reporter=tap "build/test/**/*.test.js" > "$WORK/typescript-driver-$d-tests.tap" 2>&1) ||
		status=$?
	expect "typescript driver $d unit tests exit status" "$status" 0
	pass=$(sed -n 's/^# pass \([0-9]*\)$/\1/p' "$WORK/typescript-driver-$d-tests.tap" | tail -n 1)
	fail=$(sed -n 's/^# fail \([0-9]*\)$/\1/p' "$WORK/typescript-driver-$d-tests.tap" | tail -n 1)
	skipped=$(sed -n 's/^# skipped \([0-9]*\)$/\1/p' "$WORK/typescript-driver-$d-tests.tap" | tail -n 1)
	want=$(tr ' ' '\n' <<< "$TS_DRIVER_TESTS" | sed -n "s/^$d=//p")
	expect "typescript driver $d unit tests" "${pass:-0}/${fail:-?}/${skipped:-0}" "$want"
	status=0
	packed=$(cd "$folder" && mkdir -p build && npm pack --pack-destination build --silent 2>/dev/null | tail -n 1) || status=$?
	expect "typescript driver $d npm pack exit status" "$status" 0
	if [ "$d" = opensearch ]; then pack_files=$TS_DRIVER_PACK_FILES; TS_DRIVER_PACK_FILES=$TS_DRIVER_OPENSEARCH_PACK_FILES; fi
	expect "typescript driver $d npm pack files" "$(tar tzf "$folder/build/$packed" | wc -l | tr -d ' ')" "$TS_DRIVER_PACK_FILES"
	if [ "$d" = opensearch ]; then TS_DRIVER_PACK_FILES=$pack_files; fi
done

status=0
sync=$(node "$(native "$drivers/tools/sync_runtime.mjs")" --check --jar "$VECDSL_CLI_JAR" 2>&1) || status=$?
printf '%s\n' "$sync" > "$WORK/typescript-drivers-runtime.txt"
# @vecdsl/driver-opensearch ships the shared result-shape module as well; its line is
# checked here and left out of the count of runtimes below (one runtime per driver)
if [[ " $TS_DRIVERS " == *" opensearch "* ]]; then
	expect "typescript drivers: the result-shape module of opensearch equals the generated one" \
		"$(grep -c '^opensearch: the shipped result-shape module equals the generated one$' <<< "$sync" || true)" 1
	sync=$(grep -v ': the shipped result-shape module equals the generated one$' <<< "$sync" || true)
fi
expect "typescript drivers sync_runtime.mjs --check --jar exit status" "$status" 0
# A driver that ships the shared result-shape module (mongodb) prints a second line for it; the count
# below is of runtimes, one per driver (a module that differs fails the exit status above)
sync=$(grep -v 'result-shape module equals the generated one' <<< "$sync" || true)
expect "typescript drivers: shipped runtimes equal to the generated ones" "$(grep -c 'equals the generated one' <<< "$sync")" \
	"$(wc -w <<< "$TS_DRIVERS" | tr -d ' ')"

# TCK Execute per driver: an embedded instance per case (:memory: for DuckDB, a fresh folder for LanceDB)
run_tck() {
	local name=$1 target=$2 url=$3 want=$4
	status=0
	tck=$(cd "$ROOT" && "$PYTHON" vdbc-tck/run_tck.py --host typescript --adapter "node vdbc-typescript/tck/adapter.mjs" \
		--level execute --target "$target" --url "$url" --out "$(native "$WORK/tck-typescript-$target")" 2>&1) || status=$?
	printf '%s\n' "$tck" > "$WORK/typescript-driver-$target-tck.txt"
	[ "$status" -eq 0 ] || tck_failures "$WORK/tck-typescript-$target"
	expect "typescript driver $name TCK Execute exit status" "$status" 0
	expect "typescript driver $name TCK Execute" "$(grep -o '^[0-9]* checks, [0-9]* cases: .* skipped' <<< "$tck")" "$want"
}
run_tck duckdb duckdb "vecdsl:duckdb::memory:" "$TS_DRIVER_DUCKDB_TCK"
run_tck lancedb lancedb "vecdsl:lancedb:{tmp}/lancedb" "$TS_DRIVER_LANCEDB_TCK"

finish
