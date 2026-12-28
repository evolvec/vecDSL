#!/usr/bin/env bash
# The Java drivers of VDBC (vdbc-java/drivers): io.github.evolvec.vecdsl:vecdsl-driver-duckdb and vecdsl-driver-lancedb
# 0.1.0, vecdsl-driver-qdrant and vecdsl-driver-pgvector 0.1.0. A javac-only build that proves itself (the pattern of vdbc-java/core/check.sh;
# Maven Central is not needed).
#   bash vdbc-java/drivers/check.sh [duckdb] [lancedb] [qdrant] [pgvector]   the steps below (default all four)
#   bash vdbc-java/drivers/check.sh chroma weaviate   the Chroma and Weaviate drivers, built only when
#                                                    named (their SDK jars are not in every job's jar folder)
#   bash vdbc-java/drivers/check.sh --no-tests [vendor...]    steps 1 to 4 only
#   bash vdbc-java/drivers/check.sh --classpath <vendor>      steps 1 to 4 quietly, then print the driver jar and its SDK jars
# 1. The SDK jars: every jar of <vendor>/jars.sha256 (the generated program's pom.xml with its transitive dependencies,
#    `mvn dependency:copy-dependencies`) in VECDSL_JAVA_JARS (a folder, default vdbc-java/drivers/target/jars, which
#    .gitignore leaves out; a path without spaces, because the runner splits --adapter into words), each by name and
#    SHA-256.
# 2. The shipped runtime: tools/sync_runtime.py --check (the generated runtime byte for byte, package line aside).
# 3. Build: the driver and its runtime copy against the core's jar and the SDK, javac --release 21 -Xlint:all -Werror.
#    -path is off: a vendor jar's manifest Class-Path may name jars the driver does not use (ojdbc17 names oraclepki.jar).
# 4. The jar: <vendor>/target/vecdsl-driver-<vendor>-0.1.0.jar (classes, the ServiceLoader entry, the runtime source as
#    META-INF/vecdsl/runtime/<Vendor>Runtime.java, LICENSE, NOTICE). Not published.
# 5. Unit tests: a main-class runner (<vendor>/src/test/java), with the toolchain jar; LanceDB with
#    --add-opens=java.base/java.nio=ALL-UNNAMED (Apache Arrow's memory module).
# Needs a JDK 21 or later, Python 3, the core's jar (bash vdbc-java/core/check.sh --no-tests builds it when missing)
# and the toolchain jar (VECDSL_CLI_JAR, else vecdsl-cli/target/vecdsl-cli.jar).
set -u
here="$(cd "$(dirname "$0")" && pwd)"
root="$(cd "$here/../.." && pwd)"
sep=":"
if command -v cygpath > /dev/null 2>&1; then here="$(cygpath -m "$here")"; root="$(cygpath -m "$root")"; sep=";"; fi
# Git Bash: pass ";" class paths to javac and java unchanged
export MSYS_NO_PATHCONV=1
tests=1
print_cp=0
vendors=()
for arg in "$@"; do
  case "$arg" in
    --no-tests) tests=0 ;;
    --classpath) print_cp=1; tests=0 ;;
    duckdb|lancedb|qdrant|pgvector) vendors+=("$arg") ;;
    vespa) vendors+=("$arg") ;;
    mongodb) vendors+=("$arg") ;;
    redis) vendors+=("$arg") ;;
    opensearch) vendors+=("$arg") ;;
    chroma) vendors+=("$arg") ;;
    weaviate) vendors+=("$arg") ;;
    elasticsearch) vendors+=("$arg") ;;
    milvus) vendors+=("$arg") ;;
    pinecone) vendors+=("$arg") ;;
    oracledb) vendors+=("$arg") ;;
    *) echo "unknown argument: $arg"; exit 2 ;;
  esac
done
[ ${#vendors[@]} -eq 0 ] && default_milvus=1
[ ${#vendors[@]} -eq 0 ] && default_release=1
[ ${#vendors[@]} -eq 0 ] && default_elasticsearch=1
[ ${#vendors[@]} -eq 0 ] && default_opensearch=1
[ ${#vendors[@]} -eq 0 ] && default_redis=1
[ ${#vendors[@]} -eq 0 ] && default_mongodb=1
[ ${#vendors[@]} -eq 0 ] && default_vespa=1
[ ${#vendors[@]} -eq 0 ] && vendors=(duckdb lancedb qdrant pgvector)
[ "${default_vespa:-0}" = 1 ] && vendors+=(vespa)
[ "${default_mongodb:-0}" = 1 ] && vendors+=(mongodb)
[ "${default_redis:-0}" = 1 ] && vendors+=(redis)
[ "${default_opensearch:-0}" = 1 ] && vendors+=(opensearch)
[ "${default_elasticsearch:-0}" = 1 ] && vendors+=(elasticsearch)
[ "${default_milvus:-0}" = 1 ] && vendors+=(milvus)
[ "${default_release:-0}" = 1 ] && vendors+=(pinecone oracledb)
py=python3
command -v "$py" > /dev/null 2>&1 || py=python
jars="${VECDSL_JAVA_JARS:-$here/target/jars}"
if command -v cygpath > /dev/null 2>&1; then jars="$(cygpath -m "$jars")"; fi
cli="${VECDSL_CLI_JAR:-$root/vecdsl-cli/target/vecdsl-cli.jar}"
if command -v cygpath > /dev/null 2>&1; then cli="$(cygpath -m "$cli")"; fi
core="$root/vdbc-java/core/target/vecdsl-driver-0.1.0.jar"
out() { if [ "$print_cp" -eq 0 ]; then echo "$@"; fi; }
quiet() { grep -v "Picked up" || true; }
if [ ! -f "$cli" ]; then echo "no toolchain jar: $cli (set VECDSL_CLI_JAR)"; exit 1; fi
if [ ! -f "$core" ]; then bash "$root/vdbc-java/core/check.sh" --no-tests > /dev/null 2>&1 || { echo "the core's jar cannot be built (vdbc-java/core/check.sh --no-tests)"; exit 1; }; fi
[ "$print_cp" -eq 0 ] && javac -version 2>&1 | quiet
out "toolchain jar: $cli (md5 $(md5sum "$cli" | cut -d' ' -f1)); SDK jars: $jars"
status=0
for vendor in "${vendors[@]}"; do
  d="$here/$vendor"
  Vendor="$(echo "${vendor:0:1}" | tr a-z A-Z)${vendor:1}"
  [ "$vendor" = opensearch ] && Vendor=OpenSearch # OpenSearchRuntime, OpenSearchDriverTests
  out "== $vendor"
  # 1. the SDK jars, by name and hash (Git Bash's sha256sum writes "hash *name")
  cp_sdk=""
  missing=0
  while read -r hash name; do
    [ -z "$hash" ] && continue
    name="${name#\*}"
    if [ ! -f "$jars/$name" ]; then echo "1. SDK jars: $name is missing in $jars"; missing=1; continue; fi
    got="$(sha256sum "$jars/$name" | cut -d' ' -f1)"
    if [ "$got" != "$hash" ]; then echo "1. SDK jars: $name has SHA-256 $got, expected $hash"; missing=1; continue; fi
    cp_sdk="$cp_sdk$sep$jars/$name"
  done < "$d/jars.sha256"
  if [ "$missing" -ne 0 ]; then status=1; continue; fi
  out "1. SDK jars: $(grep -c . "$d/jars.sha256") jars by name and SHA-256: ok"
  # 2. the shipped runtime
  mkdir -p "$d/target"
  if ! "$py" "$here/tools/sync_runtime.py" --check > "$d/target/sync.txt" 2>&1; then echo "2. runtime: differs"; cat "$d/target/sync.txt"; status=1; continue; fi
  out "2. runtime: $(grep "^$vendor:" "$d/target/sync.txt")"
  # 3. build
  rm -rf "$d/target/classes" "$d/target/test-classes"
  mkdir -p "$d/target/classes"
  (cd "$d" && find src/main/java -name "*.java" | LC_ALL=C sort > target/sources.txt)
  # The generated Milvus runtime calls one deprecated SDK method
  # (GetResp.getGetResults), so its copy is compiled first with -Xlint:all,-deprecation -Werror and the driver's own
  # classes then with -Xlint:all -Werror against it
  sdk_only="$cp_sdk"
  if [ "$vendor" = milvus ]; then
    mkdir -p "$d/target/runtime-classes"
    (cd "$d" && grep "/runtime/" target/sources.txt > target/runtime-sources.txt && grep -v "/runtime/" target/sources.txt > target/driver-sources.txt && mv target/driver-sources.txt target/sources.txt)
    (cd "$d" && javac --release 21 -Xlint:all,-deprecation,-path -Werror -encoding UTF-8 -cp "$core$cp_sdk" -d target/runtime-classes @target/runtime-sources.txt) 2>&1 | quiet | grep -v "^Note: "
    if [ "${PIPESTATUS[0]}" -ne 0 ]; then echo "3. build: FAILED (the runtime copy)"; status=1; continue; fi
    cp_sdk="$cp_sdk$sep$d/target/runtime-classes"
  fi
  (cd "$d" && javac --release 21 -Xlint:all,-path -Werror -encoding UTF-8 -cp "$core$cp_sdk" -d target/classes @target/sources.txt) 2>&1 | quiet
  if [ "${PIPESTATUS[0]}" -ne 0 ]; then echo "3. build: FAILED"; status=1; continue; fi
  if [ "$vendor" = milvus ]; then # the runtime classes join the driver's
    cp -r "$d/target/runtime-classes/." "$d/target/classes/"
    cp_sdk="$sdk_only"
    out "   the runtime copy compiled before them: javac --release 21 -Xlint:all,-deprecation -Werror: ok"
  fi
  out "3. build: javac --release 21 -Xlint:all -Werror: ok ($(wc -l < "$d/target/sources.txt" | tr -d ' ') files, the runtime copy included)"
  # 4. the jar
  cp -r "$d/src/main/resources/." "$d/target/classes/"
  mkdir -p "$d/target/classes/META-INF/vecdsl/runtime"
  cp "$d/src/main/java/org/ftn/vecdsl/vdbc/driver/$vendor/runtime/${Vendor}Runtime.java" "$d/target/classes/META-INF/vecdsl/runtime/"
  # The shared result-shape module the MongoDB runtime calls ships beside it
  if [ "$vendor" = mongodb ]; then cp "$d/src/main/java/org/ftn/vecdsl/vdbc/driver/$vendor/runtime/Shapes.java" "$d/target/classes/META-INF/vecdsl/runtime/"; fi
  # the Weaviate runtime calls Shapes as well
  if [ "$vendor" = weaviate ]; then cp "$d/src/main/java/org/ftn/vecdsl/vdbc/driver/$vendor/runtime/Shapes.java" "$d/target/classes/META-INF/vecdsl/runtime/"; fi
  # the LanceDB and Vespa runtimes call Shapes as well
  case $vendor in lancedb|vespa) cp "$d/src/main/java/org/ftn/vecdsl/vdbc/driver/$vendor/runtime/Shapes.java" "$d/target/classes/META-INF/vecdsl/runtime/" ;; esac
  # the Milvus runtime calls Shapes as well
  if [ "$vendor" = milvus ]; then cp "$d/src/main/java/org/ftn/vecdsl/vdbc/driver/$vendor/runtime/Shapes.java" "$d/target/classes/META-INF/vecdsl/runtime/"; fi
  cp "$d/LICENSE" "$d/NOTICE" "$d/target/classes/META-INF/"
  jarfile="$d/target/vecdsl-driver-$vendor-0.1.0.jar"
  rm -f "$jarfile"
  (cd "$d/target/classes" && jar --create --file "$jarfile" .) 2>&1 | quiet
  out "4. jar: target/vecdsl-driver-$vendor-0.1.0.jar ($(jar tf "$jarfile" 2>/dev/null | grep -vc '/$') entries)"
  run_cp="$core$sep$cli$sep$jarfile$cp_sdk"
  # --classpath: the driver's jar and its SDK jars (the adapter adds the core, the toolchain and itself)
  if [ "$print_cp" -eq 1 ]; then echo "$jarfile$cp_sdk"; continue; fi
  # 5. unit tests
  if [ "$tests" -eq 1 ]; then
    mkdir -p "$d/target/test-classes"
    (cd "$d" && find src/test/java -name "*.java" | LC_ALL=C sort > target/test-sources.txt)
    (cd "$d" && javac --release 21 -Xlint:all,-path -Werror -encoding UTF-8 -cp "$run_cp" -d target/test-classes @target/test-sources.txt) 2>&1 | quiet
    if [ "${PIPESTATUS[0]}" -ne 0 ]; then echo "5. unit tests: the tests do not compile"; status=1; continue; fi
    flags=""
    [ "$vendor" = "lancedb" ] && flags="--add-opens=java.base/java.nio=ALL-UNNAMED"
    # shellcheck disable=SC2086
    (cd "$root" && java $flags -cp "$run_cp$sep$d/target/test-classes" "org.ftn.vecdsl.vdbc.driver.$vendor.${Vendor}DriverTests") 2>&1 | quiet | tee "$d/target/tests.txt" | grep -v "^ok "
    last="$(tail -n 1 "$d/target/tests.txt")"
    echo "5. $last"
    case "$last" in *" 0 failed"*) ;; *) status=1 ;; esac
  fi
done
if [ "$print_cp" -eq 0 ]; then
  if [ "$status" -eq 0 ]; then echo "java drivers: all checks passed (${vendors[*]})"; else echo "java drivers: FAILED"; fi
fi
exit "$status"
