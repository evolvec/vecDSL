#!/usr/bin/env bash
# Job "packaging" (VDBC D19): builds and checks the PyPI distributions, never
# publishes them (no credentials, no upload; release.yml builds the files of a release with it).
#   1. the tests of ci/release_files.py; a fresh venv with build and twine
#   2. sdist and wheel of the core, of each driver of $DRIVERS (vdbc-python/), of vecdsl-mcp, vecdsl-lint and the Python
#      builder, into the work folder's dist/: one of each per project, so a new driver in DRIVERS changes no number here
#   3. twine check of every file, and no BuildBackendWarning about the license in the build logs (PEP 639 metadata)
#   4. the vecdsl-toolchain platform wheel from build-cli's jar on the job's JDK (jlink with jmods); its tag and its
#      license expression
#   5. the install test: a clean venv without JAVA_HOME and without java on the PATH, pip install of the
#      built wheels of the core (with its duckdb extra), the DuckDB driver and the toolchain, then the README tutorial
#      of vdbc-python/core
# Needs build-cli's jar, a JDK 21 with jmods (JAVA_HOME or jlink on the PATH) and network access to PyPI.
# shellcheck source=lib.sh
source "$(dirname "$0")/lib.sh"

status=0
"$PYTHON" "$(native "$ROOT/ci/test_release_files.py")" > "$WORK/packaging-release-files.txt" 2>&1 || status=$?
tail -n 3 "$WORK/packaging-release-files.txt"
expect "test_release_files.py exit status" "$status" 0

venv=$WORK/venv-packaging
dist=$WORK/dist
rm -rf "$venv" "$dist" "$WORK/dist-toolchain"
"$PYTHON" -m venv "$venv"
if [ -x "$venv/Scripts/python.exe" ]; then py=$venv/Scripts/python.exe; else py=$venv/bin/python; fi
status=0
"$py" -m pip install -q --upgrade pip build twine > "$WORK/packaging-pip.txt" 2>&1 || status=$?
expect "pip install of build and twine" "$status" 0

projects=("$ROOT/vdbc-python/core")
for d in $DRIVERS; do projects+=("$ROOT/vdbc-python/drivers/$d"); done
# setuptools leaves a folder build/ in the source, which .gitignore does not cover for the builder: build a copy
rm -rf "$WORK/builder-python"
cp -R "$ROOT/builders/python" "$WORK/builder-python"
projects+=("$ROOT/vecdsl-mcp" "$ROOT/vecdsl-lint" "$WORK/builder-python")
: > "$WORK/packaging-build.txt"
status=0
for p in "${projects[@]}"; do
	"$py" -m build --sdist --wheel --outdir "$(native "$dist")" "$(native "$p")" >> "$WORK/packaging-build.txt" 2>&1 || status=$?
done
expect "python -m build of every project" "$status" 0
expect "sdists and wheels" "$(find "$dist" -name '*.tar.gz' | wc -l | tr -d ' ') $(find "$dist" -name '*.whl' | wc -l | tr -d ' ')" \
	"${#projects[@]} ${#projects[@]}"
expect "license warnings of the build backend" "$(grep -c 'project.license. as a TOML table' "$WORK/packaging-build.txt" || true)" 0
status=0
"$py" -m twine check --strict "$dist"/* > "$WORK/packaging-twine.txt" 2>&1 || status=$?
expect "twine check --strict exit status" "$status" 0
expect "twine check PASSED" "$(grep -c 'PASSED' "$WORK/packaging-twine.txt" || true)" "$((${#projects[@]} * 2))"
expect "license expressions of the wheels" "$("$py" -c "
import glob, sys, zipfile
found = set()
for wheel in glob.glob(sys.argv[1] + '/*.whl'):
    with zipfile.ZipFile(wheel) as archive:
        meta = next(n for n in archive.namelist() if n.endswith('.dist-info/METADATA'))
        found.update(l.split(': ', 1)[1] for l in archive.read(meta).decode().splitlines() if l.startswith('License-Expression: '))
print(' '.join(sorted(found)))" "$(native "$dist")")" "Apache-2.0"

jar=$(native "$ROOT/vecdsl-cli/target/vecdsl-cli.jar")
status=0
"$py" "$ROOT/vdbc-python/toolchain/tools/build_wheel.py" --jar "$jar" --out "$(native "$WORK/dist-toolchain")" \
	> "$WORK/packaging-toolchain.txt" 2>&1 || status=$?
tail -n 3 "$WORK/packaging-toolchain.txt"
expect "toolchain wheel build" "$status" 0
wheel=$(ls "$WORK"/dist-toolchain/vecdsl_toolchain-*.whl 2> /dev/null | head -n 1)
"$py" -m twine check --strict "$wheel" > "$WORK/packaging-twine-toolchain.txt" 2>&1 || status=$?
expect "twine check of the toolchain wheel" "$(grep -c 'PASSED' "$WORK/packaging-twine-toolchain.txt" || true)" 1

status=0
"$PYTHON" "$ROOT/vdbc-python/toolchain/tools/install_test.py" --dist "$(native "$dist")" \
	--toolchain-wheel "$(native "$wheel")" --venv "$(native "$WORK/venv-install")" > "$WORK/packaging-install.txt" 2>&1 ||
	status=$?
tail -n 4 "$WORK/packaging-install.txt"
expect "install test without a JDK" "$status" 0
finish
