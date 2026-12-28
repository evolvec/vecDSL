#!/usr/bin/env bash
# The TypeScript builder @vecdsl/builder (vdbc/BUILDERS.md, section 10): npm ci (TypeScript 5.9.3, @types/node), tsc
# --strict on the package, the builder TCK (test/tck.test.ts with node:test: canonical hash, round trip of the 28
# samples in both styles, committed examples, stress refusal, strings, the four typing cases, run-time checks), and
# `npm pack` into build/ (nothing is published).  Run from anywhere:  bash builders/typescript/check.sh
# Needs Node 22 with npm, a JDK 21 and the toolchain jar (VECDSL_CLI_JAR, else vecdsl-cli/target/vecdsl-cli.jar).
set -u
cd "$(dirname "$0")"
node --version
npm ci --no-audit --no-fund --silent || { echo "npm ci: FAILED"; exit 1; }
node node_modules/typescript/bin/tsc --version
node node_modules/typescript/bin/tsc -p tsconfig.json || { echo "tsc (package): FAILED"; exit 1; }
node node_modules/typescript/bin/tsc -p tsconfig.test.json || { echo "tsc (tests, examples): FAILED"; exit 1; }
echo "tsc --strict: ok (package, tests, examples)"
mkdir -p build
node --test --test-reporter=tap build/test/tck.test.js > build/tck.tap 2>&1
status=$?
grep -E "^not ok|^# (tests|pass|fail|skipped)" build/tck.tap
pass=$(sed -n 's/^# pass \([0-9]*\)$/\1/p' build/tck.tap | tail -n 1)
fail=$(sed -n 's/^# fail \([0-9]*\)$/\1/p' build/tck.tap | tail -n 1)
skipped=$(sed -n 's/^# skipped \([0-9]*\)$/\1/p' build/tck.tap | tail -n 1)
echo "builder TCK (typescript): ${pass:-0} passed, ${fail:-?} failed, ${skipped:-0} skipped"
[ "$status" -eq 0 ] || { echo "TCK: FAILED (build/tck.tap)"; exit 1; }
packed=$(npm pack --pack-destination build --silent 2>/dev/null | tail -n 1)
[ -f "build/$packed" ] || { echo "npm pack: FAILED"; exit 1; }
echo "npm pack: build/$packed ($(tar tzf "build/$packed" | wc -l | tr -d ' ') files; not published)"
