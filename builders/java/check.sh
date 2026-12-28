#!/usr/bin/env bash
# The Java builder (vdbc/BUILDERS.md, section 10): javac --release 21 -Xlint:all -Werror on the package (no
# third-party dependency), then the builder TCK (tck/BuilderTck.java) against `vecdsl serve`.
#   bash builders/java/check.sh                    compile and run the TCK
#   bash builders/java/check.sh --regen-examples   rewrite examples/samples from the samples' IR
# Needs a JDK 21 and the toolchain jar (VECDSL_CLI_JAR, else vecdsl-cli/target/vecdsl-cli.jar). Build output goes
# to builders/java/target/ (ignored by git).
set -u
cd "$(dirname "$0")"
root="$(cd ../.. && pwd)"
sep=":"
# javac and java of a Windows JDK read C:/... paths and ';' as the class path separator, not Git Bash's.
if command -v cygpath > /dev/null 2>&1; then root="$(cygpath -m "$root")"; sep=";"; fi
# Git Bash: pass class paths to javac and java unchanged (its argument conversion can rewrite a ";" list holding
# "C:/..." as if it were a POSIX ":" list)
export MSYS_NO_PATHCONV=1
mkdir -p target
find src/main/java -name "*.java" | LC_ALL=C sort > target/sources.txt
javac -version 2>&1 | grep -v "Picked up"
javac --release 21 -Xlint:all -Werror -encoding UTF-8 -d target/classes @target/sources.txt 2>&1 | grep -v "Picked up"
if [ "${PIPESTATUS[0]}" -ne 0 ]; then echo "javac: FAILED"; exit 1; fi
echo "javac --release 21 -Xlint:all -Werror: ok ($(wc -l < target/sources.txt | tr -d ' ') files)"
mkdir -p target/classes/META-INF && cp LICENSE NOTICE target/classes/META-INF/
printf 'Automatic-Module-Name: org.ftn.vecdsl.builder\n' > target/manifest.txt
jar --create --file target/vecdsl-builder-0.1.0.jar --manifest target/manifest.txt -C target/classes . \
  && echo "jar: target/vecdsl-builder-0.1.0.jar (not published)"
javac --release 21 -Xlint:all -Werror -encoding UTF-8 -cp target/classes -d target/tck tck/BuilderTck.java 2>&1 | grep -v "Picked up"
if [ "${PIPESTATUS[0]}" -ne 0 ]; then echo "javac tck: FAILED"; exit 1; fi
# Prepare equality: with the Java core's jar, PrepareEquality is compiled and the core and the
# toolchain jar join the class path; without it the case is skipped with that reason.
cp_run="target/classes${sep}target/tck"
core_jar="$root/vdbc-java/core/target/vecdsl-driver-0.1.0.jar"
cli_jar="${VECDSL_CLI_JAR:-$root/vecdsl-cli/target/vecdsl-cli.jar}"
if command -v cygpath > /dev/null 2>&1; then cli_jar="$(cygpath -m "$cli_jar")"; fi
if [ -f "$core_jar" ] && [ -f "$cli_jar" ]; then
  javac --release 21 -Xlint:all -Werror -encoding UTF-8 -cp "target/classes${sep}${core_jar}" -d target/tck \
    tck/PrepareEquality.java 2>&1 | grep -v "Picked up"
  if [ "${PIPESTATUS[0]}" -ne 0 ]; then echo "javac PrepareEquality: FAILED"; exit 1; fi
  cp_run="${cp_run}${sep}${core_jar}${sep}${cli_jar}"
  echo "prepare equality: the Java core $core_jar"
fi
java -cp "$cp_run" org.ftn.vecdsl.builder.tck.BuilderTck --root "$root" "$@" 2>&1 | grep -v "Picked up"
exit "${PIPESTATUS[0]}"
