#!/usr/bin/env bash
# Job "java-core": the Java core of VDBC (vdbc-java). vdbc-java/core/check.sh (the API proof against
# vdbc/api/java, javac --release 21 -Xlint:all -Werror, the coverage index against the toolchain jar, the jar, the unit
# tests with the fake driver end to end), the TCK at level Core with the Java adapter through the unchanged runner, and
# the Python-Java prepare equality over every sample and target. Needs vecdsl-cli/target/vecdsl-cli.jar from the job
# build-cli (or VECDSL_CLI_JAR), a JDK 21 and Python 3.11 or later. The fake driver's end-to-end case compiles a
# generated module, whose runtime imports Gson: GSON_JAR, else ~/.m2, else Maven Central with its SHA-256 checked.
# shellcheck source=lib.sh
source "$(dirname "$0")/lib.sh"

export VECDSL_CLI_JAR="${VECDSL_CLI_JAR:-$(native "$ROOT/vecdsl-cli/target/vecdsl-cli.jar")}"
gson_sha=dd0ce1b55a3ed2080cb70f9c655850cda86c206862310009dcb5e5c95265a5e0
gson="${GSON_JAR:-$HOME/.m2/repository/com/google/code/gson/gson/2.13.2/gson-2.13.2.jar}"
if [ ! -f "$gson" ]; then
	gson="$WORK/gson-2.13.2.jar"
	[ -f "$gson" ] || curl -fsSL -o "$gson" \
		https://repo1.maven.org/maven2/com/google/code/gson/gson/2.13.2/gson-2.13.2.jar || rm -f "$gson"
fi
if [ -f "$gson" ]; then
	expect "gson 2.13.2 SHA-256" "$(sha256sum "$gson" | cut -d' ' -f1)" "$gson_sha"
	export GSON_JAR="$(native "$gson")"
fi

status=0
core=$(bash "$ROOT/vdbc-java/core/check.sh" 2>&1) || status=$?
printf '%s\n' "$core" > "$WORK/java-core-check.txt"
expect "vdbc-java/core/check.sh exit status" "$status" 0
expect "java core API proof" "$(grep -o '^1. API proof: .*: ok' <<< "$core" | sed 's/ (.*)//')" \
	"1. API proof: the core compiles against vdbc/api/java unchanged, javac --release 21 -Xlint:all -Werror: ok"
expect "java core coverage index" "$(grep -o '^3. index: .*' <<< "$core")" \
	"3. index: 14 files, SHA256SUMS ok, byte for byte the toolchain jar's"
expect "java core unit tests" "$(grep -o '^unit tests (java core): [0-9]* passed, [0-9]* failed, [0-9]* skipped' <<< "$core")" \
	"unit tests (java core): $JAVA_CORE_TESTS"

# the adapter as a java command (a "bash" word would find Windows' System32 bash.exe before Git's)
classpath=$(cd "$ROOT" && bash vdbc-java/tck/adapter.sh --classpath)
status=0
tck=$(cd "$ROOT" && "$PYTHON" vdbc-tck/run_tck.py --host java --adapter "java -cp \"$classpath\" org.ftn.vecdsl.vdbc.tck.Adapter" \
	--level core --out "$(native "$WORK/tck-java")" 2>&1) || status=$?
printf '%s\n' "$tck" > "$WORK/java-tck-core.txt"
expect "TCK Core with the Java adapter exit status" "$status" 0
expect "TCK Core with the Java adapter" "$(grep -o '^[0-9]* checks, [0-9]* cases: .* skipped' <<< "$tck")" "$JAVA_TCK_CORE"

venv="$WORK/java-core-venv"
rm -rf "$venv"
"$PYTHON" -m venv "$venv"
if [ -x "$venv/Scripts/python.exe" ]; then jpython="$venv/Scripts/python.exe"; else jpython="$venv/bin/python"; fi
status=0
"$jpython" -m pip install -q -e "$(native "$ROOT/vdbc-python/core")" || status=$?
expect "pip install -e vdbc-python/core exit status" "$status" 0
status=0
equality=$(cd "$ROOT" && "$jpython" vdbc-java/tools/equality.py --out "$(native "$WORK/java-equality")" 2>&1) || status=$?
printf '%s\n' "$equality" > "$WORK/java-equality.txt"
expect "Python-Java prepare equality exit status" "$status" 0
expect "Python-Java prepare equality" "$(grep -o '^equality: .*' <<< "$equality")" "equality: $JAVA_EQUALITY"

finish
