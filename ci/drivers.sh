#!/usr/bin/env bash
# Job "drivers": the Python core and the vendor drivers of vdbc-python (DRIVERS in expected.env), without any vendor server.
#   1. a fresh venv in the work folder: pip install the core (with dev) and the drivers (milvus with lite)
#   2. sync_runtime.py --jar: every shipped runtime (and the vecdsl_shapes of OpenSearch and MongoDB) equals what vecdsl gen writes
#   3. pytest of each driver with the toolchain (VECDSL_CLI_JAR) and no VECDSL_TEST_* server variable: the unit tests
#      on fakes and the embedded engines (DuckDB, LanceDB, Qdrant local mode, Milvus Lite) and the Pinecone tests'
#      in-memory stub (a child process on free ports); server and API-mock tests skip
#   4. mypy --strict of the core and of each driver package, stubtest of vdbc/api/python against the core
#   5. the unit tests of the TCK library (vdbc-tck/tcklib/tests: the rule of equal scores, D27) and mypy --strict of
#      tcklib/compare.py
# Needs build-cli's jar and network access to PyPI. The runs against servers belong to release time.
# shellcheck source=lib.sh
source "$(dirname "$0")/lib.sh"

venv=$WORK/venv-drivers
rm -rf "$venv"
"$PYTHON" -m venv "$venv"
if [ -x "$venv/Scripts/python.exe" ]; then py=$venv/Scripts/python.exe; else py=$venv/bin/python; fi
# native paths: pip does not take an MSYS path (/c/...) with an extra ([dev], [lite]) on Windows
core=$(native "$ROOT/vdbc-python/core")
drivers=$(native "$ROOT/vdbc-python/drivers")
status=0
{
	"$py" -m pip install -q --upgrade pip
	args=(-e "$core[dev]")
	for d in $DRIVERS; do
		if [ "$d" = milvus ]; then args+=(-e "$drivers/milvus[lite]"); else args+=(-e "$drivers/$d"); fi
	done
	"$py" -m pip install -q "${args[@]}"
} > "$WORK/drivers-pip.txt" 2>&1 || status=$?
tail -n 5 "$WORK/drivers-pip.txt"
expect "pip install of the core and the drivers" "$status" 0

jar=$(native "$ROOT/vecdsl-cli/target/vecdsl-cli.jar")
status=0
"$py" "$drivers/tools/sync_runtime.py" --jar "$jar" > "$WORK/drivers-runtime.txt" 2>&1 || status=$?
cat "$WORK/drivers-runtime.txt"
expect "sync_runtime.py --jar exit status" "$status" 0
expect "shipped files equal to the generated ones" "$(grep -c 'equals the generated one' "$WORK/drivers-runtime.txt")" \
	"$DRIVER_RUNTIME_FILES"

for pair in $DRIVER_TESTS; do
	d=${pair%%=*}
	status=0
	(unset $(env | sed -n 's/^\(VECDSL_TEST_[A-Z_]*\)=.*/\1/p'); VECDSL_CLI_JAR=$jar "$py" -m pytest -q -p no:warnings \
		-p no:cacheprovider "$drivers/$d") > "$WORK/drivers-pytest-$d.txt" 2>&1 || status=$?
	summary=$(tail -n 1 "$WORK/drivers-pytest-$d.txt" | sed 's/ in [0-9.]*s.*//; s/=//g; s/^ *//')
	expect "pytest $d" "$summary" "$(tr '/' ' ' <<< "${pair#*=}" | sed 's/^\([0-9]*\) \([0-9]*\)$/\1 passed, \2 skipped/; s/, 0 skipped$//')"
done

status=0
"$py" -m mypy --strict "$core/src" > "$WORK/drivers-mypy.txt" 2>&1 || status=$?
for d in $DRIVERS; do
	"$py" -m mypy --strict --config-file "$drivers/$d/pyproject.toml" "$drivers/$d/src/vecdsl_driver_$d" \
		>> "$WORK/drivers-mypy.txt" 2>&1 || status=$?
done
grep -c '^Success: no issues found' "$WORK/drivers-mypy.txt" > "$WORK/drivers-mypy-count.txt" || true
expect "mypy --strict exit status" "$status" 0
expect "mypy --strict clean modules" "$(cat "$WORK/drivers-mypy-count.txt")" "$(($(wc -w <<< "$DRIVERS") + 1))"
status=0
(cd "$WORK" && MYPYPATH=$(native "$ROOT/vdbc/api/python") "$py" -m mypy.stubtest vecdsl) > "$WORK/drivers-stubtest.txt" 2>&1 ||
	status=$?
tail -n 2 "$WORK/drivers-stubtest.txt"
expect "stubtest exit status" "$status" 0

status=0
(cd "$WORK" && "$py" -m pytest -q -p no:cacheprovider "$(native "$ROOT/vdbc-tck/tcklib/tests")") > "$WORK/drivers-tcklib.txt" 2>&1 ||
	status=$?
expect "pytest vdbc-tck/tcklib/tests" "$(tail -n 1 "$WORK/drivers-tcklib.txt" | sed 's/ in [0-9.]*s.*//; s/=//g; s/^ *//')" \
	"$TCKLIB_TESTS passed"
status=0
"$py" -m mypy --strict "$(native "$ROOT/vdbc-tck/tcklib/compare.py")" > "$WORK/drivers-mypy-tcklib.txt" 2>&1 || status=$?
expect "mypy --strict tcklib/compare.py" "$status" 0

# The examples print what examples/expected holds (DuckDB and LanceDB, no server)
status=0
VECDSL_CLI_JAR=$jar "$py" "$(native "$ROOT/examples/run_all.py")" > "$WORK/drivers-examples.txt" 2>&1 || status=$?
tail -n 1 "$WORK/drivers-examples.txt"
expect "examples/run_all.py exit status" "$status" 0

finish
