#!/bin/sh
# The clean-machine test of the npm toolchain packages, run INSIDE a container without Java (node:22-slim
# or an Ubuntu 24.04 minbase image with Node 22):
#
#   docker run --rm -v <folder>:/in:ro [-v <duckdb extensions>:/ext:ro] node:22-slim sh /in/clean_machine.sh
#
# /in holds the four tarballs (vecdsl-toolchain-<platform>-0.1.0.tgz, vecdsl-toolchain-0.1.0.tgz, vecdsl-driver-0.1.0.tgz,
# vecdsl-driver-duckdb-0.1.0.tgz), tutorial.mjs (tools/clean_tutorial.mjs), program.vecDSL
# (spec/conformance/duckdb_demo) and results.json (vdbc-tck/expected/duckdb_demo/duckdb). /ext, when mounted, is the
# folder of DuckDB's vss and fts extensions (VECDSL_DUCKDB_EXTENSIONS); without it DuckDB downloads them once.
# npm needs the registry for @duckdb/node-api. Exit 0 when the tutorial printed the documented result twice (the
# first start creates the AppCDS archive, the second maps it). POSIX sh, no bash in node:22-slim's PATH guarantee.
set -eu
say() { printf '[clean] %s\n' "$*"; }

say "node $(node -v), npm $(npm -v), $(. /etc/os-release && printf '%s' "$PRETTY_NAME")"
if command -v java > /dev/null 2>&1; then say "FAIL: java is on the PATH: $(command -v java)"; exit 1; fi
if [ -n "${JAVA_HOME:-}" ]; then say "FAIL: JAVA_HOME is set"; exit 1; fi
found=$(find / -xdev \( -name java -o -name java.exe \) -type f -perm -u+x 2>/dev/null | grep -v '^/in/' | head -n 1 || true)
[ -z "$found" ] || { say "FAIL: a java executable exists before the install: $found"; exit 1; }
say "no java: not on the PATH, no JAVA_HOME, no java executable on the file system"

platform=$(node -p 'process.platform + "-" + process.arch')
mkdir -p /app && cd /app
npm init -y > /dev/null
npm install --no-audit --no-fund --loglevel=error \
  "/in/vecdsl-toolchain-$platform-0.1.0.tgz" /in/vecdsl-toolchain-0.1.0.tgz /in/vecdsl-driver-0.1.0.tgz \
  /in/vecdsl-driver-duckdb-0.1.0.tgz
say "installed: $(ls node_modules/@vecdsl | tr '\n' ' ')"
du -sk "node_modules/@vecdsl/toolchain-$platform" | awk '{printf "[clean] %s unpacked: %d KiB\n", $2, $1}'
[ -x "node_modules/@vecdsl/toolchain-$platform/runtime/bin/java" ] || { say "FAIL: the bundled java is not executable"; exit 1; }
node -e 'const t = require("@vecdsl/toolchain"); const r = t.resolve(); if (!r) process.exit(1);
  console.log("[clean] @vecdsl/toolchain resolves " + r.package + " " + r.version + ", runtime " + r.manifest.runtime.version)'

cp /in/tutorial.mjs ./tutorial.mjs
[ -d /ext ] && export VECDSL_DUCKDB_EXTENSIONS=/ext
for run in first second; do
  start=$(date +%s%N)
  node tutorial.mjs /in/program.vecDSL /in/results.json > "tutorial-$run.txt" 2> "tutorial-$run.err" || {
    say "FAIL: the tutorial ($run run)"; cat "tutorial-$run.txt" "tutorial-$run.err"; exit 1; }
  end=$(date +%s%N)
  sed 's/^/[clean]   /' "tutorial-$run.txt"
  say "$run run: $(( (end - start) / 1000000 )) ms (node start, prepare with the toolchain start, execute, close)"
done
ls "${XDG_CACHE_HOME:-$HOME/.cache}/vecdsl/cds/" 2>/dev/null | sed 's/^/[clean] AppCDS archive: /'
grep -q "^toolchain: package @vecdsl/toolchain (@vecdsl/toolchain-$platform 0.1.0)" tutorial-first.txt || {
  say "FAIL: the toolchain did not come from @vecdsl/toolchain"; exit 1; }
say "PASS: no Java on the machine, @vecdsl/toolchain gave the toolchain, the tutorial printed the documented result twice"
