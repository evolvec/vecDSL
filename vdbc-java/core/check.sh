#!/usr/bin/env bash
# The Java core of VDBC (vdbc-java/core, io.github.evolvec.vecdsl:vecdsl-driver 0.1.0): a javac-only build
# that proves itself (the pattern of builders/java/check.sh; Maven Central is not needed).
#   bash vdbc-java/core/check.sh            the five steps below
#   bash vdbc-java/core/check.sh --no-tests compile, prove the API and build the jar only
# 1. API proof: the core compiles against vdbc/api/java unchanged (every declaration, the sketch's Spi included),
#    javac --release 21 -Xlint:all -Werror.
# 2. Build: the API declarations (all but spi/Spi.java, whose bodies only throw) plus the core, the core's Spi with the
#    sketch's public signatures (compared with javap), -Werror.
# 3. The coverage index: the fourteen files are byte for byte the toolchain jar's (SHA256SUMS).
# 4. The jar: target/vecdsl-driver-0.1.0.jar (API, core, index, ServiceLoader entry, LICENSE, NOTICE). Not published.
# 5. The tutorial of README.md (examples/Tutorial.java) prepares, inspects and reaches VC005 without a driver.
# 6. Unit tests: a main-class runner (src/test/java, CoreTests), the toolchain jar on the class path; the end-to-end
#    case with a fake driver needs Gson 2.13.2 (GSON_JAR, else ~/.m2) to compile a generated module, else it is
#    skipped with that reason.
# 7. The deadline tests of D33 (DeadlineTests), in a JVM of their own.
# Needs a JDK 21 and the toolchain jar (VECDSL_CLI_JAR, else vecdsl-cli/target/vecdsl-cli.jar).
set -u
cd "$(dirname "$0")"
root="$(cd ../.. && pwd)"
sep=":"
if command -v cygpath > /dev/null 2>&1; then root="$(cygpath -m "$root")"; sep=";"; fi
# Git Bash: pass class paths to javac and java unchanged (its argument conversion can rewrite a ";" list holding
# "C:/..." as if it were a POSIX ":" list)
export MSYS_NO_PATHCONV=1
jar_cli="${VECDSL_CLI_JAR:-$root/vecdsl-cli/target/vecdsl-cli.jar}"
if command -v cygpath > /dev/null 2>&1; then jar_cli="$(cygpath -m "$jar_cli")"; fi
if [ ! -f "$jar_cli" ]; then echo "no toolchain jar: $jar_cli (set VECDSL_CLI_JAR)"; exit 1; fi
api="$root/vdbc/api/java"
quiet() { grep -v "Picked up" || true; }
mkdir -p target
rm -rf target/api-proof target/classes target/test-classes
javac -version 2>&1 | quiet
echo "toolchain jar: $jar_cli (md5 $(md5sum "$jar_cli" | cut -d' ' -f1))"

# 1. API proof
# relative paths: a javac argfile splits an absolute path that holds a space (BE_RELATIVE_ARGFILE, D35)
find ../../vdbc/api/java -name "*.java" | LC_ALL=C sort > target/api-sources.txt
find src/main/java -name "*.java" ! -path "*/spi/Spi.java" | LC_ALL=C sort > target/core-sources.txt
cat target/api-sources.txt target/core-sources.txt > target/proof-sources.txt
javac --release 21 -Xlint:all -Werror -encoding UTF-8 -cp "$jar_cli" -d target/api-proof @target/proof-sources.txt 2>&1 | quiet
if [ "${PIPESTATUS[0]}" -ne 0 ]; then echo "1. API proof: FAILED"; exit 1; fi
echo "1. API proof: the core compiles against vdbc/api/java unchanged ($(wc -l < target/api-sources.txt | tr -d ' ') API files, $(wc -l < target/core-sources.txt | tr -d ' ') core files), javac --release 21 -Xlint:all -Werror: ok"

# 2. Build
grep -v "/spi/Spi.java" target/api-sources.txt > target/sources.txt
find src/main/java -name "*.java" | LC_ALL=C sort >> target/sources.txt
javac --release 21 -Xlint:all -Werror -encoding UTF-8 -cp "$jar_cli" -d target/classes @target/sources.txt 2>&1 | quiet
if [ "${PIPESTATUS[0]}" -ne 0 ]; then echo "2. build: FAILED"; exit 1; fi
cp -r src/main/resources/. target/classes/
javap -public -cp target/api-proof org.ftn.vecdsl.vdbc.spi.Spi 2>&1 | quiet | grep -v "^Compiled" > target/spi-sketch.txt
javap -public -cp target/classes org.ftn.vecdsl.vdbc.spi.Spi 2>&1 | quiet | grep -v "^Compiled" > target/spi-core.txt
if ! diff target/spi-sketch.txt target/spi-core.txt > /dev/null; then echo "2. build: the core's Spi differs from the sketch's public signatures"; diff target/spi-sketch.txt target/spi-core.txt; exit 1; fi
echo "2. build: javac --release 21 -Xlint:all -Werror: ok ($(wc -l < target/sources.txt | tr -d ' ') files); spi.Spi public signatures equal the sketch's (javap)"

# 3. The coverage index
index=src/main/resources/org/ftn/vecdsl/vdbc/core/index
mkdir -p target/jar-index
(cd target/jar-index && jar xf "$jar_cli" org/ftn/vecDSL/coverage/index/ 2>&1 | quiet)
(cd target/jar-index/org/ftn/vecDSL/coverage/index && sha256sum *.json) > target/jar-index.sha256
(cd "$index" && sha256sum -c --quiet SHA256SUMS) || { echo "3. index: the files differ from SHA256SUMS"; exit 1; }
# hash and name only: Git Bash's sha256sum writes "hash *name" (binary mode), Linux's "hash  name"
sums() { awk '{ name = $2; sub(/^\*/, "", name); print $1, name }' "$1"; }
if ! diff <(sums "$index/SHA256SUMS") <(sums target/jar-index.sha256) > /dev/null; then
  echo "3. index: the core's coverage index differs from the toolchain jar's"; exit 1
fi
echo "3. index: $(wc -l < "$index/SHA256SUMS" | tr -d ' ') files, SHA256SUMS ok, byte for byte the toolchain jar's"

# 4. The jar
mkdir -p target/classes/META-INF && cp LICENSE NOTICE target/classes/META-INF/
printf 'Automatic-Module-Name: org.ftn.vecdsl.vdbc\nImplementation-Title: vecdsl-driver\nImplementation-Version: 0.1.0\n' > target/manifest.txt
rm -f target/vecdsl-driver-0.1.0.jar
jar --create --file target/vecdsl-driver-0.1.0.jar --manifest target/manifest.txt -C target/classes . 2>&1 | quiet; [ -f target/vecdsl-driver-0.1.0.jar ] \
  && echo "4. jar: target/vecdsl-driver-0.1.0.jar ($(jar tf target/vecdsl-driver-0.1.0.jar 2>&1 | quiet | wc -l | tr -d ' ') entries, not published)"
if [ "${1:-}" = "--no-tests" ]; then exit 0; fi

# 5. The tutorial
rm -rf target/examples
javac --release 21 -Xlint:all -Werror -encoding UTF-8 -cp target/vecdsl-driver-0.1.0.jar -d target/examples examples/Tutorial.java 2>&1 | quiet
if [ "${PIPESTATUS[0]}" -ne 0 ]; then echo "5. tutorial: javac FAILED"; exit 1; fi
tutorial=$(java -cp "target/vecdsl-driver-0.1.0.jar${sep}${jar_cli}${sep}target/examples" Tutorial 2>&1 | quiet)
if ! grep -q "^bound: VC005 " <<< "$tutorial"; then echo "5. tutorial: FAILED"; echo "$tutorial"; exit 1; fi
echo "5. tutorial: $(grep -c '^[0-9] ' <<< "$tutorial") statements prepared, $(grep -o '^unbound: VB003' <<< "$tutorial"), then $(grep -o '^bound: VC005' <<< "$tutorial" | cut -c8-) (level VDBC Core)"

# 6. Unit tests
gson="${GSON_JAR:-$HOME/.m2/repository/com/google/code/gson/gson/2.13.2/gson-2.13.2.jar}"
if command -v cygpath > /dev/null 2>&1 && [ -f "$gson" ]; then gson="$(cygpath -m "$gson")"; fi
cp_test="target/vecdsl-driver-0.1.0.jar${sep}${jar_cli}"
if [ -f "$gson" ]; then cp_test="${cp_test}${sep}${gson}"; else gson=""; fi
find src/test/java -name "*.java" | LC_ALL=C sort > target/test-sources.txt
javac --release 21 -Xlint:all -Werror -encoding UTF-8 -cp "$cp_test" -d target/test-classes @target/test-sources.txt 2>&1 | quiet
if [ "${PIPESTATUS[0]}" -ne 0 ]; then echo "5. unit tests: javac FAILED"; exit 1; fi
java -cp "${cp_test}${sep}target/test-classes" -Dvecdsl.root="$root" -Dvecdsl.gson="$gson" \
  org.ftn.vecdsl.vdbc.core.CoreTests 2>&1 | quiet
status="${PIPESTATUS[0]}"

# 7. Core-owned deadlines (D33): a fake driver that never returns, in a JVM of its own
java -cp "${cp_test}${sep}target/test-classes" org.ftn.vecdsl.vdbc.core.DeadlineTests 2>&1 | quiet
deadlines="${PIPESTATUS[0]}"
[ "$status" -eq 0 ] && [ "$deadlines" -eq 0 ]
