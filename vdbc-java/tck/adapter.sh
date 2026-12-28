#!/usr/bin/env bash
# The Java adapter of the VDBC TCK (vdbc-tck/ADAPTER.md), run by the unchanged runner from the repository root:
#   python vdbc-tck/run_tck.py --host java --adapter "bash vdbc-java/tck/adapter.sh" --level core
#   python vdbc-tck/run_tck.py --host java --adapter "bash vdbc-java/tck/adapter.sh duckdb" --level execute \
#       --target duckdb --url vecdsl:duckdb::memory:
# Builds the class path: the core jar (bash vdbc-java/core/check.sh --no-tests builds it), the toolchain jar
# (VECDSL_CLI_JAR, else vecdsl-cli/target/vecdsl-cli.jar) and the adapter's classes, compiled here when missing or
# older than the sources. The leading words duckdb and lancedb, qdrant and pgvector add those
# Java drivers: each driver's jar and SDK jars, built by bash vdbc-java/drivers/check.sh --classpath <vendor> (SDK jars
# from VECDSL_JAVA_JARS), and the JVM flag --add-opens=java.base/java.nio=ALL-UNNAMED that Apache Arrow (LanceDB) needs.
# The server targets are reset between cases by tcklib/servers.py, run by the Python of VECDSL_TCK_PYTHON (else
# python3, else python) with the vendor's Python SDK installed (qdrant-client, psycopg, chromadb-client,
# weaviate-client); Weaviate's gRPC port comes from VECDSL_WEAVIATE_GRPC_PORT (default 50051). Standard output is the
# protocol; the build's messages go to standard error.
#   bash vdbc-java/tck/adapter.sh [vendor...] --classpath   builds, then prints the class path (with the platform's
#                                               separator) for --adapter "java -cp <it> ...Adapter"
set -u
here="$(cd "$(dirname "$0")" && pwd)"
root="$(cd "$here/../.." && pwd)"
sep=":"
if command -v cygpath > /dev/null 2>&1; then here="$(cygpath -m "$here")"; root="$(cygpath -m "$root")"; sep=";"; fi
# Git Bash: pass ";" class paths to javac and java unchanged
export MSYS_NO_PATHCONV=1
core="$root/vdbc-java/core/target/vecdsl-driver-0.1.0.jar"
cli="${VECDSL_CLI_JAR:-$root/vecdsl-cli/target/vecdsl-cli.jar}"
if command -v cygpath > /dev/null 2>&1; then cli="$(cygpath -m "$cli")"; fi
vendors=()
while [ $# -gt 0 ] && case "$1" in duckdb|lancedb|qdrant|pgvector) true ;; *) false ;; esac; do vendors+=("$1"); shift; done
while [ $# -gt 0 ] && case "$1" in mongodb) true ;; *) false ;; esac; do vendors+=("$1"); shift; done
while [ $# -gt 0 ] && case "$1" in vespa) true ;; *) false ;; esac; do vendors+=("$1"); shift; done
while [ $# -gt 0 ] && case "$1" in chroma|weaviate) true ;; *) false ;; esac; do vendors+=("$1"); shift; done
while [ $# -gt 0 ] && case "$1" in milvus) true ;; *) false ;; esac; do vendors+=("$1"); shift; done
while [ $# -gt 0 ] && case "$1" in elasticsearch) true ;; *) false ;; esac; do vendors+=("$1"); shift; done
while [ $# -gt 0 ] && case "$1" in opensearch) true ;; *) false ;; esac; do vendors+=("$1"); shift; done
while [ $# -gt 0 ] && case "$1" in redis) true ;; *) false ;; esac; do vendors+=("$1"); shift; done
while [ $# -gt 0 ] && case "$1" in pinecone|oracledb) true ;; *) false ;; esac; do vendors+=("$1"); shift; done
if [ ! -f "$core" ]; then bash "$root/vdbc-java/core/check.sh" --no-tests >&2 || exit 1; fi
out="$here/target/classes"
stamp="$out/org/ftn/vecdsl/vdbc/tck/Adapter.class"
stale=0
[ -f "$stamp" ] || stale=1
for src in "$here"/src/org/ftn/vecdsl/vdbc/tck/*.java "$core"; do [ "$src" -nt "$stamp" ] && stale=1; done
if [ "$stale" -eq 1 ]; then
  mkdir -p "$out"
  javac --release 21 -Xlint:all -Werror -encoding UTF-8 -cp "$core" -d "$out" "$here"/src/org/ftn/vecdsl/vdbc/tck/*.java 2>&1 | grep -v "Picked up" >&2
  if [ "${PIPESTATUS[0]}" -ne 0 ]; then echo "adapter: javac failed" >&2; exit 1; fi
fi
drivers=""
flags=()
for vendor in ${vendors[@]+"${vendors[@]}"}; do
  line="$(bash "$root/vdbc-java/drivers/check.sh" --classpath "$vendor" | tail -n 1)"
  case "$line" in *"vecdsl-driver-$vendor-"*) drivers="$drivers$sep$line" ;; *) echo "adapter: the $vendor driver cannot be built: $line" >&2; exit 1 ;; esac
done
[ ${#vendors[@]} -gt 0 ] && flags=(--add-opens=java.base/java.nio=ALL-UNNAMED)
if [ "${1:-}" = "--classpath" ]; then
  echo "${core}${sep}${cli}${sep}${out}${drivers}"
  exit 0
fi
exec java ${flags[@]+"${flags[@]}"} -cp "${core}${sep}${cli}${sep}${out}${drivers}" org.ftn.vecdsl.vdbc.tck.Adapter "$@"
