#!/usr/bin/env bash
# vecDSL embedded in Java (vdbc-java/embedded, io.github.evolvec.vecdsl:vecdsl-embedded 0.1.0): a
# javac-only build that proves itself (the pattern of vdbc-java/core/check.sh; Maven Central is not needed).
#   bash vdbc-java/embedded/check.sh            the four steps below
#   bash vdbc-java/embedded/check.sh --no-tests build and jar only
# 1. Build: the helper against the core's jar, javac --release 21 -Xlint:all -Werror.
# 2. The jar: target/vecdsl-embedded-0.1.0.jar (classes, LICENSE, NOTICE). Not published.
# 3. The tutorial (examples/EmbeddedTutorial.java, duckdb_demo as a text block) prepares, binds and reaches VC005
#    without a driver (level VDBC Core).
# 4. Unit tests: a main-class runner (src/test/java, EmbeddedTests) with the toolchain jar. The DuckDB cases also put
#    vecdsl-driver-duckdb (vdbc-java/drivers/duckdb/target, built by vdbc-java/drivers/check.sh) and its SDK
#    jars (VECDSL_JAVA_JARS, default vdbc-java/drivers/target/jars) on the class path; when they are absent those cases
#    are skipped with the reason. The DuckDB extensions come from VECDSL_DUCKDB_EXTENSIONS when it is set.
# Needs a JDK 21 or later, the core's jar (bash vdbc-java/core/check.sh --no-tests builds it when missing) and the
# toolchain jar (VECDSL_CLI_JAR, else vecdsl-cli/target/vecdsl-cli.jar).
set -u
cd "$(dirname "$0")"
here="$(pwd)"
root="$(cd ../.. && pwd)"
sep=":"
if command -v cygpath > /dev/null 2>&1; then here="$(cygpath -m "$here")"; root="$(cygpath -m "$root")"; sep=";"; fi
export MSYS_NO_PATHCONV=1
quiet() { grep -v "Picked up" || true; }
cli="${VECDSL_CLI_JAR:-$root/vecdsl-cli/target/vecdsl-cli.jar}"
if command -v cygpath > /dev/null 2>&1; then cli="$(cygpath -m "$cli")"; fi
if [ ! -f "$cli" ]; then echo "no toolchain jar: $cli (set VECDSL_CLI_JAR)"; exit 1; fi
core="$root/vdbc-java/core/target/vecdsl-driver-0.1.0.jar"
if [ ! -f "$core" ]; then bash "$root/vdbc-java/core/check.sh" --no-tests > /dev/null 2>&1 || { echo "the core's jar cannot be built (vdbc-java/core/check.sh --no-tests)"; exit 1; }; fi
rm -rf target/classes target/test-classes target/examples
mkdir -p target
javac -version 2>&1 | quiet
echo "toolchain jar: $cli (md5 $(md5sum "$cli" | cut -d' ' -f1)); core jar: md5 $(md5sum "$core" | cut -d' ' -f1)"

# 1. Build
find src/main/java -name "*.java" | LC_ALL=C sort > target/sources.txt
javac --release 21 -Xlint:all -Werror -encoding UTF-8 -cp "$core" -d target/classes @target/sources.txt 2>&1 | quiet
if [ "${PIPESTATUS[0]}" -ne 0 ]; then echo "1. build: FAILED"; exit 1; fi
echo "1. build: javac --release 21 -Xlint:all -Werror: ok ($(wc -l < target/sources.txt | tr -d ' ') files)"

# 2. The jar
mkdir -p target/classes/META-INF && cp LICENSE NOTICE target/classes/META-INF/
printf 'Automatic-Module-Name: org.ftn.vecdsl.vdbc.embedded\nImplementation-Title: vecdsl-embedded\nImplementation-Version: 0.1.0\n' > target/manifest.txt
rm -f target/vecdsl-embedded-0.1.0.jar
jar --create --file target/vecdsl-embedded-0.1.0.jar --manifest target/manifest.txt -C target/classes . 2>&1 | quiet
[ -f target/vecdsl-embedded-0.1.0.jar ] || { echo "2. jar: FAILED"; exit 1; }
echo "2. jar: target/vecdsl-embedded-0.1.0.jar ($(jar tf target/vecdsl-embedded-0.1.0.jar 2>&1 | quiet | wc -l | tr -d ' ') entries, not published)"
if [ "${1:-}" = "--no-tests" ]; then exit 0; fi
cp_main="target/vecdsl-embedded-0.1.0.jar${sep}${core}${sep}${cli}"

# 3. The tutorial, at level VDBC Core
javac --release 21 -Xlint:all -Werror -encoding UTF-8 -cp "$cp_main" -d target/examples examples/EmbeddedTutorial.java 2>&1 | quiet
if [ "${PIPESTATUS[0]}" -ne 0 ]; then echo "3. tutorial: javac FAILED"; exit 1; fi
tutorial=$(cd "$root" && java -cp "${cp_main/target\//$here/target/}${sep}$here/target/examples" EmbeddedTutorial 2>&1 | quiet)
if ! grep -q "^bound: VC005 " <<< "$tutorial"; then echo "3. tutorial: FAILED"; echo "$tutorial"; exit 1; fi
echo "3. tutorial: $(grep -c '^[0-9]* [A-Za-z]* Method ' <<< "$tutorial") statements read parameters, then $(grep -o '^bound: VC005' <<< "$tutorial" | cut -c8-) (level VDBC Core)"

# 4. Unit tests (the DuckDB cases with the driver when it is built)
jars="${VECDSL_JAVA_JARS:-$root/vdbc-java/drivers/target/jars}"
if command -v cygpath > /dev/null 2>&1; then jars="$(cygpath -m "$jars")"; fi
cp_test="$here/target/vecdsl-embedded-0.1.0.jar${sep}${core}${sep}${cli}${sep}$here/target/examples"
driver="$root/vdbc-java/drivers/duckdb/target/vecdsl-driver-duckdb-0.1.0.jar"
if [ -f "$driver" ] && [ -d "$jars" ]; then
  cp_test="${cp_test}${sep}${driver}"
  for j in duckdb_jdbc-2.0.0.1.jar gson-2.13.2.jar error_prone_annotations-2.41.0.jar; do
    [ -f "$jars/$j" ] && cp_test="${cp_test}${sep}$jars/$j"
  done
fi
find src/test/java -name "*.java" | LC_ALL=C sort > target/test-sources.txt
javac --release 21 -Xlint:all -Werror -encoding UTF-8 -cp "$cp_test" -d target/test-classes @target/test-sources.txt 2>&1 | quiet
if [ "${PIPESTATUS[0]}" -ne 0 ]; then echo "4. unit tests: javac FAILED"; exit 1; fi
(cd "$root" && java -cp "${cp_test}${sep}$here/target/test-classes" -Dvecdsl.root="$root" -Dvecdsl.cli="$cli" \
  org.ftn.vecdsl.vdbc.embedded.EmbeddedTests) 2>&1 | quiet | tee target/tests.txt | grep -v "^ok "
exit "${PIPESTATUS[0]}"
