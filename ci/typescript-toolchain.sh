#!/usr/bin/env bash
# Job "typescript-toolchain": the npm toolchain packages (vdbc-typescript/toolchain). Builds the platform
# package of this machine, @vecdsl/toolchain-<platform>-<arch>, with tools/build_package.py (the Python toolchain
# wheel's runtime recipe: jdeps, jlink of the six modules with the default CDS archive, the jar, the coverage index read
# from the jar and compared with the core's, -Xshare:on and AppCDS checks, a protocol exchange whose standard output
# must be JSON only, the notices and the SPDX expression, npm pack, the tarball's files, execute bits and size budget)
# and packs @vecdsl/toolchain; then the node:test suite of vdbc-typescript/toolchain/test (the resolver, the built
# package, the protocol rule with a stale AppCDS archive, the core over the package with no java on the PATH).
# Needs Node 22.13 or later with npm, Python 3.11+, a JDK 21 with jmods (TOOLCHAIN_JDK, else JAVA_HOME; Eclipse Temurin
# 21), build-cli's jar (or VECDSL_CLI_JAR). Nothing is published. The clean-machine container test is
# vdbc-typescript/toolchain/tools/container_test.sh (CI runs it after this script).
# shellcheck source=lib.sh
source "$(dirname "$0")/lib.sh"

jar="${VECDSL_CLI_JAR:-$ROOT/vecdsl-cli/target/vecdsl-cli.jar}"
jdk="${TOOLCHAIN_JDK:-${JAVA_HOME:-}}"
toolchain="$ROOT/vdbc-typescript/toolchain"
core="$ROOT/vdbc-typescript/core"
[ -n "$jdk" ] || { echo "set TOOLCHAIN_JDK or JAVA_HOME to an Eclipse Temurin 21 JDK with jmods" >&2; exit 2; }

status=0
(cd "$core" && npm ci --no-audit --no-fund --silent && node node_modules/typescript/bin/tsc -p tsconfig.json) || status=$?
expect "typescript toolchain: the core builds (npm ci, tsc) exit status" "$status" 0

status=0
built=$("$PYTHON" "$(native "$toolchain/tools/build_package.py")" --jar "$(native "$jar")" --jdk "$(native "$jdk")" \
	--meta 2>&1) || status=$?
printf '%s\n' "$built" > "$WORK/typescript-toolchain-build.txt"
expect "typescript toolchain build_package.py exit status" "$status" 0
expect "typescript toolchain build checks" "$(grep -c '^  check: ' <<< "$built")" "$TS_TOOLCHAIN_BUILD_CHECKS"
expect "typescript toolchain packed within the budget" \
	"$(sed -n 's/.*"packed": \([0-9]*\), "unpacked": \([0-9]*\).*/\1 \2/p' <<< "$built" \
		| awk '{print ($1 <= 64*1024*1024 && $2 <= 160*1024*1024) ? "yes" : "no"}')" "yes"
expect "typescript toolchain meta package files" "$(sed -n 's/.*"package": "@vecdsl\/toolchain", .*"files": \([0-9]*\).*/\1/p' <<< "$built")" \
	"$TS_TOOLCHAIN_META_FILES"

status=0
(cd "$ROOT" && node --test --test-reporter=tap "vdbc-typescript/toolchain/test/*.test.mjs" \
	> "$WORK/typescript-toolchain-tests.tap" 2>&1) || status=$?
expect "typescript toolchain tests exit status" "$status" 0
pass=$(sed -n 's/^# pass \([0-9]*\)$/\1/p' "$WORK/typescript-toolchain-tests.tap" | tail -n 1)
fail=$(sed -n 's/^# fail \([0-9]*\)$/\1/p' "$WORK/typescript-toolchain-tests.tap" | tail -n 1)
skipped=$(sed -n 's/^# skipped \([0-9]*\)$/\1/p' "$WORK/typescript-toolchain-tests.tap" | tail -n 1)
expect "typescript toolchain tests" "${pass:-0} passed, ${fail:-?} failed, ${skipped:-0} skipped" "$TS_TOOLCHAIN_TESTS"

finish
