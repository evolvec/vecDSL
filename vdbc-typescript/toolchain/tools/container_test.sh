#!/usr/bin/env bash
# The clean-machine test of the npm toolchain packages in a container without Java: gathers the four
# tarballs, the tutorial and its expected result into one folder and runs tools/clean_machine.sh inside the image.
#
#   bash vdbc-typescript/toolchain/tools/container_test.sh [image]        (from the repository root; default node:22-slim)
#
# Needs Docker, and before it: tools/build_package.py --meta (build/vecdsl-toolchain-*.tgz) and the core and the
# DuckDB driver buildable with npm (this script packs both). CONTAINER_DUCKDB_EXTENSIONS, when set, is a folder with the
# Linux vss and fts extensions (v2.0.0/linux_amd64/...), mounted as /ext; otherwise the container's DuckDB downloads
# them from extensions.duckdb.org once. (VECDSL_DUCKDB_EXTENSIONS of the host is not used: on Windows or macOS it holds
# that platform's extensions.) CONTAINER_ARGS adds docker
# run options (a harness behind a proxy passes its network and CA settings). Works in Git Bash on Windows with Docker
# Desktop.
set -euo pipefail
root=$(cd "$(dirname "${BASH_SOURCE[0]}")/../../.." && pwd)
image=${1:-node:22-slim}
toolchain="$root/vdbc-typescript/toolchain"
work="$toolchain/build/container"
platform="linux-$(node -p 'process.arch')"
native() { if command -v cygpath > /dev/null 2>&1; then cygpath -w "$1"; else printf '%s\n' "$1"; fi; }

rm -rf "$work"
mkdir -p "$work"
for tarball in "vecdsl-toolchain-$platform-0.1.0.tgz" vecdsl-toolchain-0.1.0.tgz; do
	[ -f "$toolchain/build/$tarball" ] || { echo "missing $toolchain/build/$tarball: run tools/build_package.py --meta" >&2; exit 2; }
	cp "$toolchain/build/$tarball" "$work/"
done
(cd "$root/vdbc-typescript/core" && npm ci --no-audit --no-fund --silent && npm pack --silent --pack-destination "$(native "$work")" > /dev/null)
(cd "$root/vdbc-typescript/drivers/duckdb" && npm ci --no-audit --no-fund --silent \
	&& npm pack --silent --pack-destination "$(native "$work")" > /dev/null)
cp "$toolchain/tools/clean_tutorial.mjs" "$work/tutorial.mjs"
cp "$toolchain/tools/clean_machine.sh" "$work/clean_machine.sh"
cp "$root/spec/conformance/duckdb_demo/program.vecDSL" "$work/program.vecDSL"
cp "$root/vdbc-tck/expected/duckdb_demo/duckdb/results.json" "$work/results.json"
ls "$work"

mounts=(-v "$(native "$work"):/in:ro")
if [ -n "${CONTAINER_DUCKDB_EXTENSIONS:-}" ]; then
	mounts+=(-v "$(native "$CONTAINER_DUCKDB_EXTENSIONS"):/ext:ro")
fi
# shellcheck disable=SC2086
MSYS_NO_PATHCONV=1 docker run --rm ${CONTAINER_ARGS:-} "${mounts[@]}" "$image" sh /in/clean_machine.sh
