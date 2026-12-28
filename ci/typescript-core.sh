#!/usr/bin/env bash
# Job "typescript-core": the VDBC core for TypeScript, @vecdsl/driver (vdbc-typescript/core). npm ci
# (TypeScript 5.9.3, @types/node 22.20.5), the shipped coverage index against the toolchain's (sync_index.mjs), tsc
# --strict on the package and on the tests (test/conformance.test.ts assigns the implementation to the declarations of
# vdbc/api/typescript/vdbc.d.ts and back), the unit tests with node:test against the toolchain, npm pack (nothing is
# published), and the VDBC TCK at level Core with the TypeScript adapter (vdbc-typescript/tck/adapter.mjs) and the
# unchanged runner. Needs Node 22.13 or later with npm, Python 3.11+ for the runner, Java 21 and the jar of build-cli
# (or VECDSL_CLI_JAR).
# shellcheck source=lib.sh
source "$(dirname "$0")/lib.sh"

export VECDSL_CLI_JAR="${VECDSL_CLI_JAR:-$(native "$ROOT/vecdsl-cli/target/vecdsl-cli.jar")}"
core="$ROOT/vdbc-typescript/core"

expect "node version 22 or later" "$(node -p 'Number(process.versions.node.split(".")[0]) >= 22')" "true"

status=0
index=$(node "$(native "$ROOT/vdbc-typescript/tools/sync_index.mjs")" 2>&1) || status=$?
expect "typescript core coverage index (sync_index.mjs) exit status" "$status" 0
expect "typescript core coverage index" "$(tail -n 1 <<< "$index")" "$TS_CORE_INDEX"

status=0
(cd "$core" && npm ci --no-audit --no-fund --silent) || status=$?
expect "typescript core npm ci exit status" "$status" 0

status=0
(cd "$core" && node node_modules/typescript/bin/tsc -p tsconfig.json) || status=$?
expect "typescript core tsc --strict (package) exit status" "$status" 0
status=0
(cd "$core" && node node_modules/typescript/bin/tsc -p tsconfig.test.json) || status=$?
expect "typescript core tsc --strict (tests, the vdbc.d.ts conformance, the tutorial) exit status" "$status" 0

status=0
(cd "$core" && node --test --test-reporter=tap "build/test/**/*.test.js" > "$WORK/typescript-core-tests.tap" 2>&1) || status=$?
expect "typescript core unit tests exit status" "$status" 0
pass=$(sed -n 's/^# pass \([0-9]*\)$/\1/p' "$WORK/typescript-core-tests.tap" | tail -n 1)
fail=$(sed -n 's/^# fail \([0-9]*\)$/\1/p' "$WORK/typescript-core-tests.tap" | tail -n 1)
skipped=$(sed -n 's/^# skipped \([0-9]*\)$/\1/p' "$WORK/typescript-core-tests.tap" | tail -n 1)
expect "typescript core unit tests" "${pass:-0} passed, ${fail:-?} failed, ${skipped:-0} skipped" "$TS_CORE_TESTS"

status=0
packed=$(cd "$core" && mkdir -p build && npm pack --pack-destination build --silent 2>/dev/null | tail -n 1) || status=$?
expect "typescript core npm pack exit status" "$status" 0
expect "typescript core npm pack files" "$(tar tzf "$core/build/$packed" | wc -l | tr -d ' ')" "$TS_CORE_PACK_FILES"

status=0
tck=$(cd "$ROOT" && "$PYTHON" vdbc-tck/run_tck.py --host typescript --adapter "node vdbc-typescript/tck/adapter.mjs" \
	--level core 2>&1) || status=$?
printf '%s\n' "$tck" > "$WORK/typescript-core-tck.txt"
expect "typescript core TCK Core exit status" "$status" 0
expect "typescript core TCK Core" "$(grep -o '^[0-9]* checks, [0-9]* cases: .* skipped' <<< "$tck")" "$TS_CORE_TCK"

finish
