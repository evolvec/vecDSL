#!/usr/bin/env bash
# Test of the platform switch of ci/java-drivers.sh: the job copied into a temporary tree
# whose mvn, java, uname, Python, check.sh and TCK adapter are stubs that answer like the real tools. On a Windows
# uname (MINGW64_NT) the stub check.sh fails the LanceDB unit tests as lance-core 14.0.2 does on native Windows (no
# win32 library); the job must skip LanceDB with the reason and exit 0.
# On a Linux uname both vendors run and the counts of ci/expected.env are expected unchanged.
#   bash ci/test_java_drivers_platform.sh        (exit 0: all cases passed; a reason per failed case)
set -euo pipefail
unset MSYS_NO_PATHCONV
here=$(cd "$(dirname "$0")" && pwd)
root=$(cd "$here/.." && pwd)
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
failures=0

make_tree() {  # make_tree <folder> <uname answer>
	local t=$1
	mkdir -p "$t/ci" "$t/stubs" "$t/vdbc-java/drivers/tools" "$t/vdbc-java/tck" "$t/vdbc-tck" "$t/vecdsl-cli/target"
	cp "$root/ci/lib.sh" "$root/ci/expected.env" "$root/ci/java-drivers.sh" "$t/ci/"
	for vendor in duckdb lancedb; do mkdir -p "$t/org.ftn.vecDSL.tests/generated/$vendor/java"; done
	printf '#!/usr/bin/env bash\necho %s\n' "$2" > "$t/stubs/uname"
	printf '#!/usr/bin/env bash\nexit 0\n' > "$t/stubs/mvn"
	printf '#!/usr/bin/env bash\necho %s 1>&2\n' "'openjdk version \"21.0.5\" 2024-10-15'" > "$t/stubs/java"
	cat > "$t/stubs/python" <<'EOF'
#!/usr/bin/env bash
# the stub Python: the version probe of lib.sh, sync_runtime.py, and run_tck.py with the expected count line
case "$1" in
-c) exit 0 ;;
vdbc-java/drivers/tools/sync_runtime.py) exit 0 ;;
vdbc-tck/run_tck.py)
	target=""
	while [ $# -gt 0 ]; do [ "$1" = --target ] && target=$2; shift; done
	# shellcheck disable=SC1091
	source ci/expected.env
	if [ "$target" = duckdb ]; then echo "$JAVA_DRIVER_DUCKDB_TCK"; else echo "$JAVA_DRIVER_LANCEDB_TCK"; fi
	[ "$target" = lancedb ] && [ "${STUB_WINDOWS:-}" = 1 ] && exit 1
	exit 0 ;;
esac
exit 0
EOF
	cat > "$t/vdbc-java/drivers/check.sh" <<'EOF'
#!/usr/bin/env bash
# the stub check.sh: DuckDB passes; LanceDB fails on Windows (JniLoader finds no win32-x86-64/lance_jni.dll)
# shellcheck disable=SC1091
source ci/expected.env
status=0
passed() {  # the summary line of a driver whose cases all pass, with the count of ci/expected.env
	local count=${JAVA_DRIVER_TESTS##*"$1"=}
	echo "unit tests (java driver $1): ${count%%/*} passed, 0 failed, 0 skipped"
}
for vendor in "$@"; do
	if [ "$vendor" = lancedb ] && [ "${STUB_WINDOWS:-}" = 1 ]; then
		echo "unit tests (java driver lancedb): 0 passed, 5 failed, 5 skipped"
		status=1
	elif [ "$vendor" = lancedb ]; then
		passed lancedb
	else
		passed duckdb
	fi
done
exit "$status"
EOF
	printf '#!/usr/bin/env bash\necho stub-classpath\n' > "$t/vdbc-java/tck/adapter.sh"
	chmod +x "$t/stubs/"* "$t/vdbc-java/drivers/check.sh" "$t/vdbc-java/tck/adapter.sh"
	: > "$t/vecdsl-cli/target/vecdsl-cli.jar"
}

run_case() {  # run_case <name> <uname answer> <STUB_WINDOWS> <expected exit> <grep pattern that must match>...
	local name=$1 answer=$2 win=$3 want=$4
	shift 4
	local t="$tmp/$name tree"
	make_tree "$t" "$answer"
	local status=0 out
	out=$(cd "$t" && PATH="$t/stubs:$PATH" PYTHON="$t/stubs/python" STUB_WINDOWS=$win CI_WORK="$t/work" \
		JAVA_DRIVERS_PLATFORM_TEST=1 bash ci/java-drivers.sh 2>&1) || status=$?
	if [ "$status" != "$want" ]; then
		echo "FAIL  $name: exit $status (expected $want)"
		printf '%s\n' "$out" | sed 's/^/      /'
		failures=$((failures + 1))
		return
	fi
	local pattern
	for pattern in "$@"; do
		if ! grep -q -- "$pattern" <<< "$out"; then
			echo "FAIL  $name: no line matching: $pattern"
			printf '%s\n' "$out" | sed 's/^/      /'
			failures=$((failures + 1))
			return
		fi
	done
	echo "ok    $name"
}

# shellcheck source=expected.env
source "$root/ci/expected.env"
duckdb_only=${JAVA_DRIVER_TESTS%% lancedb=*}
run_case windows MINGW64_NT-10.0-26100 1 0 \
	"^skip  Java LanceDB driver: unit tests and TCK Execute (lance-core ships no Windows library; run it in WSL2 or Docker)$" \
	"^ok    java driver unit tests (passed/failed/skipped): $duckdb_only$" \
	"^ok    TCK Execute duckdb with the Java adapter: $JAVA_DRIVER_DUCKDB_TCK$" \
	"java-drivers.sh: all checks passed"
run_case windows-no-lancedb-tck MINGW64_NT-10.0-26100 1 0 "^ok    TCK Execute duckdb"
if grep -q 'TCK Execute lancedb' <<< "$(cd "$tmp/windows tree" && PATH="$tmp/windows tree/stubs:$PATH" \
	PYTHON="$tmp/windows tree/stubs/python" STUB_WINDOWS=1 CI_WORK="$tmp/windows tree/work2" JAVA_DRIVERS_PLATFORM_TEST=1 \
	bash ci/java-drivers.sh 2>&1 || true)"; then
	echo "FAIL  windows: the LanceDB TCK ran"
	failures=$((failures + 1))
else
	echo "ok    windows: the LanceDB TCK did not run"
fi
run_case linux Linux 0 0 \
	"^ok    java driver unit tests (passed/failed/skipped): $JAVA_DRIVER_TESTS$" \
	"^ok    TCK Execute lancedb with the Java adapter: $JAVA_DRIVER_LANCEDB_TCK$" \
	"java-drivers.sh: all checks passed"

if [ "$failures" -ne 0 ]; then
	echo "test_java_drivers_platform.sh: $failures case(s) failed"
	exit 1
fi
echo "test_java_drivers_platform.sh: all cases passed"
