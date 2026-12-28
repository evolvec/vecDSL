#!/usr/bin/env bash
# Job "platform-core" of .github/workflows/windows.yml (decision D35): the Python parts of VDBC that every
# platform runs with the same numbers, on Linux and on Windows (Git Bash). A fresh venv with the core (with dev) and the
# embedded drivers DuckDB and LanceDB; the core's unit tests (vdbc-python/core/tests, with the toolchain); the two
# drivers' unit tests (their DRIVER_TESTS numbers); the VDBC TCK at level Core with the Python adapter
# (vdbc-tck/tools/python_adapter.py) and the unchanged runner. The TypeScript and Java hosts' TCK Core run in
# typescript-core.sh and java-core.sh, next to this script in the same workflow. Needs Python 3.11 or later, Java 21,
# the jar of build-cli (or VECDSL_CLI_JAR) and PyPI. Every path handed to Python is native (PLATFORMS.md, rule P1).
# shellcheck source=lib.sh
source "$(dirname "$0")/lib.sh"

export VECDSL_CLI_JAR="${VECDSL_CLI_JAR:-$(native "$ROOT/vecdsl-cli/target/vecdsl-cli.jar")}"
venv="$WORK/platform-core-venv"
rm -rf "$venv"
"$PYTHON" -m venv "$(native "$venv")"
if [ -x "$venv/Scripts/python.exe" ]; then py=$venv/Scripts/python.exe; else py=$venv/bin/python; fi
core=$(native "$ROOT/vdbc-python/core")
drivers=$(native "$ROOT/vdbc-python/drivers")
status=0
{
	"$py" -m pip install -q --upgrade pip
	"$py" -m pip install -q -e "$core[dev]" -e "$drivers/duckdb" -e "$drivers/lancedb"
} > "$WORK/platform-core-pip.txt" 2>&1 || status=$?
tail -n 5 "$WORK/platform-core-pip.txt"
expect "platform core: pip install of the core, duckdb and lancedb exit status" "$status" 0

# pytest's last line without the time: "73 passed, 2 skipped"
summary() { tail -n 1 "$1" | sed 's/ in [0-9.]*s.*//; s/=//g; s/^ *//; s/ *$//'; }
no_servers() { env | sed -n 's/^\(VECDSL_TEST_[A-Z_]*\)=.*/\1/p'; }

status=0
(cd "$WORK" && unset $(no_servers) && "$py" -m pytest -q -p no:warnings -p no:cacheprovider "$core/tests") \
	> "$WORK/platform-core-pytest-core.txt" 2>&1 || status=$?
expect "platform core: pytest vdbc-python/core exit status" "$status" 0
expect "platform core: pytest vdbc-python/core" "$(summary "$WORK/platform-core-pytest-core.txt")" "$PY_CORE_TESTS"

for d in duckdb lancedb; do
	pair=$(tr ' ' '\n' <<< "$DRIVER_TESTS" | grep "^$d=")
	want=$(tr '/' ' ' <<< "${pair#*=}" | sed 's/^\([0-9]*\) \([0-9]*\)$/\1 passed, \2 skipped/; s/, 0 skipped$//')
	status=0
	(cd "$WORK" && unset $(no_servers) && "$py" -m pytest -q -p no:warnings -p no:cacheprovider "$drivers/$d") \
		> "$WORK/platform-core-pytest-$d.txt" 2>&1 || status=$?
	expect "platform core: pytest driver $d exit status" "$status" 0
	expect "platform core: pytest driver $d" "$(summary "$WORK/platform-core-pytest-$d.txt")" "$want"
done

# the adapter command: run_tck.py splits it like a command line (shlex), so the interpreter's path is quoted (a
# checkout folder may hold a space)
status=0
tck=$(cd "$ROOT" && "$py" vdbc-tck/run_tck.py --host python \
	--adapter "\"$(native "$py")\" vdbc-tck/tools/python_adapter.py" --level core \
	--out "$(native "$WORK/tck-python-core")" 2>&1) || status=$?
printf '%s\n' "$tck" > "$WORK/platform-core-tck.txt"
expect "platform core: TCK Core with the Python adapter exit status" "$status" 0
expect "platform core: TCK Core with the Python adapter" "$(grep -o '^[0-9]* checks, [0-9]* cases: .* skipped' <<< "$tck")" \
	"$PY_TCK_CORE"

finish
