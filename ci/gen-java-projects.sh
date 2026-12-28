#!/usr/bin/env bash
# Generates the Java projects of org.ftn.vecDSL.tests/generated/<name>/java with the toolchain when they are missing.
# That folder is not committed (.gitignore), so a fresh checkout (GitHub CI) has no pom.xml for the SDK jars that
# ci/java-drivers.sh and ci/java-drivers-servers.sh copy with Maven. The pins therefore still come from the generator.
# Usage: bash ci/gen-java-projects.sh duckdb lancedb [qdrant qdrant-full ...]; a name ending in -full uses the
# vendor's _full sample, any other name its _demo sample. A project that exists is left alone.
set -uo pipefail
# shellcheck source=lib.sh
source "$(dirname "$0")/lib.sh"
jar="${VECDSL_CLI_JAR:-$ROOT/vecdsl-cli/target/vecdsl-cli.jar}"
[ -f "$jar" ] || { echo "gen-java-projects: no toolchain jar at $jar" >&2; exit 2; }
failed=0
for name in "$@"; do
	vendor=${name%-full}
	if [ "$name" = "$vendor" ]; then sample="${vendor}_demo"; else sample="${vendor}_full"; fi
	target="$ROOT/org.ftn.vecDSL.tests/generated/$name/java"
	if [ -f "$target/pom.xml" ]; then echo "gen-java-projects: $name: present"; continue; fi
	source_file="$ROOT/org.ftn.vecDSL.tests/samples/$sample.vecDSL"
	tmp="$WORK/gen-java-$name"; rm -rf "$tmp"; mkdir -p "$tmp"
	if java -jar "$(native "$jar")" gen "$(native "$source_file")" --target "$vendor" --lang java -o "$(native "$tmp")" \
		> "$WORK/gen-java-$name.log" 2>&1 && [ -f "$tmp/$vendor/java/pom.xml" ]; then
		mkdir -p "$(dirname "$target")" && mv "$tmp/$vendor/java" "$target"
		echo "gen-java-projects: $name: generated from $sample ($(find "$target" -type f | wc -l) files)"
	else
		echo "gen-java-projects: $name: vecdsl gen failed or wrote no pom.xml (log: $WORK/gen-java-$name.log)" >&2
		cat "$WORK/gen-java-$name.log" >&2; failed=1
	fi
done
exit $failed
