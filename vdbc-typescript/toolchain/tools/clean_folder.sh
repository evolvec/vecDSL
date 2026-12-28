#!/usr/bin/env bash
# The clean-machine test of the npm toolchain packages on this machine, without a container (for Windows,
# where no node:22-slim container runs a win32 package): a new application folder, the four tarballs installed with
# npm, and the tutorial run twice with every PATH folder that holds a java removed and JAVA_HOME, VECDSL_CLI_JAR and
# VECDSL_TOOLCHAIN unset, so that only @vecdsl/toolchain can give the toolchain.
#
#   bash vdbc-typescript/toolchain/tools/clean_folder.sh          (from the repository root, Git Bash on Windows)
#
# Needs tools/build_package.py --meta first (build/vecdsl-toolchain-<platform>-0.1.0.tgz and vecdsl-toolchain-0.1.0.tgz);
# packs the core and the DuckDB driver itself. VECDSL_DUCKDB_EXTENSIONS is used when set, otherwise
# DuckDB downloads its extensions once. Exit 0 when the tutorial printed the documented result twice.
set -euo pipefail
root=$(cd "$(dirname "${BASH_SOURCE[0]}")/../../.." && pwd)
toolchain="$root/vdbc-typescript/toolchain"
native() { if command -v cygpath > /dev/null 2>&1; then cygpath -w "$1"; else printf '%s\n' "$1"; fi; }
say() { printf '[clean] %s\n' "$*"; }
platform=$(node -p 'process.platform + "-" + process.arch')
app="$toolchain/build/clean-folder/app-$(date +%Y%m%d%H%M%S)"
mkdir -p "$app/../tarballs"
tarballs=$(cd "$app/../tarballs" && pwd)
for tarball in "vecdsl-toolchain-$platform-0.1.0.tgz" vecdsl-toolchain-0.1.0.tgz; do
	[ -f "$toolchain/build/$tarball" ] || { echo "missing $toolchain/build/$tarball: run tools/build_package.py --meta" >&2; exit 2; }
	cp "$toolchain/build/$tarball" "$tarballs/"
done
(cd "$root/vdbc-typescript/core" && npm ci --no-audit --no-fund --silent && npm pack --silent --pack-destination "$(native "$tarballs")" > /dev/null)
(cd "$root/vdbc-typescript/drivers/duckdb" && npm ci --no-audit --no-fund --silent \
	&& npm pack --silent --pack-destination "$(native "$tarballs")" > /dev/null)

# PATH without any folder that holds a java
clean=""
IFS=: read -r -a folders <<< "$PATH"
for folder in "${folders[@]}"; do
	[ -n "$folder" ] || continue
	if [ -e "$folder/java" ] || [ -e "$folder/java.exe" ]; then say "PATH without $folder (it holds a java)"; continue; fi
	clean="${clean:+$clean:}$folder"
done
cd "$app"
npm init -y > /dev/null
npm install --no-audit --no-fund --loglevel=error "$(native "$tarballs/vecdsl-toolchain-$platform-0.1.0.tgz")" \
	"$(native "$tarballs/vecdsl-toolchain-0.1.0.tgz")" "$(native "$tarballs/vecdsl-driver-0.1.0.tgz")" \
	"$(native "$tarballs/vecdsl-driver-duckdb-0.1.0.tgz")"
say "installed in $(native "$app"): $(ls node_modules/@vecdsl | tr '\n' ' ')"
cp "$toolchain/tools/clean_tutorial.mjs" tutorial.mjs
program=$(native "$root/spec/conformance/duckdb_demo/program.vecDSL")
expected=$(native "$root/vdbc-tck/expected/duckdb_demo/duckdb/results.json")
node=$(command -v node)
if PATH="$clean" "$BASH" -c 'command -v java' > /dev/null 2>&1; then say "FAIL: java still found on the cleaned PATH"; exit 1; fi
status=0
for run in first second; do
	start=$(date +%s%N)
	env -u JAVA_HOME -u VECDSL_CLI_JAR -u VECDSL_TOOLCHAIN -u JAVA_TOOL_OPTIONS PATH="$clean" \
		"$node" tutorial.mjs "$program" "$expected" > "tutorial-$run.txt" 2>&1 || status=1
	end=$(date +%s%N)
	sed 's/^/[clean]   /' "tutorial-$run.txt"
	say "$run run without java: $(( (end - start) / 1000000 )) ms"
done
[ "$status" -eq 0 ] || { say "FAIL"; exit 1; }
grep -q "^toolchain: package @vecdsl/toolchain (@vecdsl/toolchain-$platform 0.1.0)" tutorial-first.txt || {
	say "FAIL: the toolchain did not come from @vecdsl/toolchain"; exit 1; }
say "PASS: no java on the PATH, @vecdsl/toolchain-$platform gave the toolchain, the tutorial printed the documented result twice"
