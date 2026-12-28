#!/usr/bin/env bash
# Job "mcp": the vecDSL MCP server (vecdsl-mcp) without any vendor server.
#   1. a fresh venv in the work folder: pip install the core, the DuckDB driver and vecdsl-mcp (with dev)
#   2. tools/sync_resources.py: the grammar, the IR schema, SEMANTICS.md and the samples it ships equal spec/
#   3. pytest of vecdsl-mcp with the toolchain (VECDSL_CLI_JAR): a real MCP client over stdio against the server in a
#      child process (every tool, resource and prompt; the README tutorial on DuckDB; read-only refusals)
#   4. mypy --strict of vecdsl_mcp
#   5. python -m build of vecdsl-mcp and twine check --strict; the wheel holds the 32 resource files
# Needs build-cli's jar and network access to PyPI.
# shellcheck source=lib.sh
source "$(dirname "$0")/lib.sh"

venv=$WORK/venv-mcp
rm -rf "$venv"
"$PYTHON" -m venv "$venv"
if [ -x "$venv/Scripts/python.exe" ]; then py=$venv/Scripts/python.exe; else py=$venv/bin/python; fi
core=$(native "$ROOT/vdbc-python/core")
duckdb=$(native "$ROOT/vdbc-python/drivers/duckdb")
mcp=$(native "$ROOT/vecdsl-mcp")
status=0
{
	"$py" -m pip install -q --upgrade pip
	"$py" -m pip install -q -e "$core" -e "$duckdb" -e "$mcp[dev]" build twine
} > "$WORK/mcp-pip.txt" 2>&1 || status=$?
tail -n 5 "$WORK/mcp-pip.txt"
expect "pip install of the core, the DuckDB driver and vecdsl-mcp" "$status" 0

status=0
"$py" "$mcp/tools/sync_resources.py" > "$WORK/mcp-resources.txt" 2>&1 || status=$?
cat "$WORK/mcp-resources.txt"
expect "sync_resources.py" "$(tail -n 1 "$WORK/mcp-resources.txt")" "$MCP_RESOURCES"

jar=$(native "$ROOT/vecdsl-cli/target/vecdsl-cli.jar")
status=0
(cd "$WORK" && unset $(env | sed -n 's/^\(VECDSL_MCP_[A-Z_]*\)=.*/\1/p') && VECDSL_CLI_JAR=$jar "$py" -m pytest -q \
	-p no:warnings -p no:cacheprovider "$mcp/tests") > "$WORK/mcp-pytest.txt" 2>&1 || status=$?
tail -n 3 "$WORK/mcp-pytest.txt"
expect "pytest vecdsl-mcp" "$(tail -n 1 "$WORK/mcp-pytest.txt" | sed 's/ in [0-9.]*s.*//; s/=//g; s/^ *//')" \
	"$MCP_TESTS passed"

status=0
"$py" -m mypy --strict --config-file "$mcp/pyproject.toml" "$mcp/src/vecdsl_mcp" > "$WORK/mcp-mypy.txt" 2>&1 ||
	status=$?
tail -n 1 "$WORK/mcp-mypy.txt"
expect "mypy --strict vecdsl_mcp" "$status" 0

rm -rf "$WORK/dist-mcp"
status=0
"$py" -m build --sdist --wheel --outdir "$(native "$WORK/dist-mcp")" "$mcp" > "$WORK/mcp-build.txt" 2>&1 || status=$?
expect "python -m build vecdsl-mcp" "$status" 0
status=0
"$py" -m twine check --strict "$WORK"/dist-mcp/* > "$WORK/mcp-twine.txt" 2>&1 || status=$?
expect "twine check --strict" "$(grep -c PASSED "$WORK/mcp-twine.txt")" 2
wheel=$(native "$(ls "$WORK"/dist-mcp/*.whl)")
expect "resource files in the wheel" "$("$py" -c 'import sys, zipfile; names = zipfile.ZipFile(sys.argv[1]).namelist(); print(sum(1 for n in names if "/data/" in n))' "$wheel")" 32
rm -rf "$mcp/build" "$mcp"/src/*.egg-info

finish
