#!/usr/bin/env bash
# Compile the builder spikes (vdbc/BUILDERS.md, section 10): TypeScript 5.9 with tsc --strict, Java 21 with javac.
# Each negative case must fail with its expected message. Run from the repository root:  bash builders/spikes/check.sh
set -u
cd "$(dirname "$0")"
fail=0
work="$(mktemp -d)"
# javac and java of a Windows JDK read C:/... paths, not Git Bash's /tmp/...
if command -v cygpath > /dev/null 2>&1; then work="$(cygpath -m "$work")"; fi
echo "== TypeScript"
( cd ts && { [ -f node_modules/typescript/bin/tsc ] || npm install --no-audit --no-fund --silent; } && node node_modules/typescript/bin/tsc --version && node node_modules/typescript/bin/tsc -p tsconfig.json ) && echo "tsc --strict: ok (nodes.ts, usage.ts, usage-errors.ts with 4 expected errors)" || { echo "tsc: FAILED"; fail=1; }
echo "== Java"
javac -version 2>&1 | grep -v "Picked up"
if javac --release 21 -Xlint:all -Werror -d "$work/classes" java/org/ftn/vecdsl/builder/spike/*.java 2>&1 | grep -v "Picked up"; [ "${PIPESTATUS[0]}" -eq 0 ]; then
  echo "javac --release 21: ok"
  java -cp "$work/classes" org.ftn.vecdsl.builder.spike.Usage 2>&1 | grep -v "Picked up" | head -2
else echo "javac: FAILED"; fail=1; fi
for f in java/negative/*.java; do
  expected="$(head -1 "$f" | sed 's#^// expect: ##')"
  if javac --release 21 -cp "$work/classes" -d "$work/negative" "$f" 2>&1 | grep -qF "$expected"; then
    echo "rejected as expected: $(basename "$f") ($expected)"
  else echo "NOT REJECTED as expected: $f"; fail=1; fi
done
rm -rf "$work"
[ "$fail" -eq 0 ] && echo "spikes: all compiled and every negative case rejected" || echo "spikes: FAILED"
exit "$fail"
