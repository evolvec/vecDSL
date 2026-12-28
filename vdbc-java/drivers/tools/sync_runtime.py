#!/usr/bin/env python3
"""Check (or write) the generated Java runtime library each Java driver ships against the one the toolchain generates.

Each Java driver of vdbc-java/drivers ships the generated
runtime library of its vendor byte for byte as `vecdsl gen --target <vendor> --lang java` writes it, with one difference: the generator puts the
runtime into the program's own package (`package vecdsl.<program>;`, the only placeholder of the template,
`{{java.package}}`), and the driver's copy lives in the package `org.ftn.vecdsl.vdbc.driver.<vendor>.runtime`. The
driver compiles that copy (its `Client` builds the connection the driver owns, so the code that opens a database is
the generated code) and ships the same source in its jar as `META-INF/vecdsl/runtime/<Vendor>Runtime.java`, the file
the runtime identity check of SPEC 9.1 and D22 compares a generated module's runtime with, package line aside.

The generator renders the file from `org.ftn.vecDSL/.../generator/<vendor>/java/<Vendor>Runtime.java.template` with the
`{{key}}` placeholders of `<vendor>.properties`; this tool renders it the same way, or, with `--jar`, takes it from
`vecdsl gen` itself and replaces the package line.

Usage (from the repository root):
  python vdbc-java/drivers/tools/sync_runtime.py                 # check every Java driver; exit 1 on a difference
  python vdbc-java/drivers/tools/sync_runtime.py --check         # the same (the CI form)
  python vdbc-java/drivers/tools/sync_runtime.py --write         # write the rendered files into the drivers
  python vdbc-java/drivers/tools/sync_runtime.py --jar vecdsl-cli/target/vecdsl-cli.jar   # compare with vecdsl gen
"""

from __future__ import annotations

import argparse
import re
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
DRIVERS = ROOT / "vdbc-java" / "drivers"
GENERATORS = ROOT / "org.ftn.vecDSL" / "src" / "org" / "ftn" / "vecDSL" / "generator"
VENDORS = {"duckdb": "Duckdb", "lancedb": "Lancedb", "qdrant": "Qdrant", "pgvector": "Pgvector"}
"""The Java drivers and the class-name stem of their runtime (`DuckdbRuntime`, `LancedbRuntime`)."""
SAMPLES = {"duckdb": "duckdb_demo", "lancedb": "vespa_demo", "qdrant": "qdrant_demo", "pgvector": "pgvector_demo"}
"""A sample `vecdsl gen` accepts for the vendor (lancedb_demo is refused on LanceDB by its field limits; the runtime
file does not depend on the program apart from the package line)."""
VENDORS["vespa"] = "Vespa"
SAMPLES["vespa"] = "vespa_demo"
VENDORS["mongodb"] = "Mongodb"
SAMPLES["mongodb"] = "mongodb_demo"
VENDORS["redis"] = "Redis"
SAMPLES["redis"] = "redis_demo"
VENDORS["opensearch"] = "OpenSearch"
SAMPLES["opensearch"] = "opensearch_demo"
VENDORS["elasticsearch"] = "Elasticsearch"
SAMPLES["elasticsearch"] = "elasticsearch_demo"
VENDORS["milvus"] = "Milvus"
SAMPLES["milvus"] = "milvus_demo"
VENDORS["chroma"] = "Chroma"
SAMPLES["chroma"] = "chroma_demo"
VENDORS["weaviate"] = "Weaviate"
SAMPLES["weaviate"] = "weaviate_demo"
VENDORS["pinecone"] = "Pinecone"
SAMPLES["pinecone"] = "pinecone_demo"
VENDORS["oracledb"] = "Oracledb"
SAMPLES["oracledb"] = "oracledb_demo"
PACKAGE = re.compile(r"^package\s+[\w.]+\s*;", re.M)


def driver_package(vendor: str) -> str:
    return f"org.ftn.vecdsl.vdbc.driver.{vendor}.runtime"


def shipped_path(vendor: str) -> Path:
    return (DRIVERS / vendor / "src" / "main" / "java" / Path(*driver_package(vendor).split("."))
            / f"{VENDORS[vendor]}Runtime.java")


def properties(vendor: str) -> dict[str, str]:
    text = (GENERATORS / vendor / f"{vendor}.properties").read_text(encoding="utf-8")
    return dict(re.findall(r"^([\w.]+)\s*=\s*(.*?)\s*$", text, re.M))


def rendered(vendor: str) -> str:
    template = (GENERATORS / vendor / "java" / f"{VENDORS[vendor]}Runtime.java.template").read_text(encoding="utf-8")
    values = {**properties(vendor), "java.package": driver_package(vendor)}
    return re.sub(r"\{\{([\w.]+)\}\}", lambda m: values[m.group(1)], template)


def generated(vendor: str, jar: str) -> str:
    """What `vecdsl gen --lang java` writes for the vendor's sample, with the driver's package line."""
    with tempfile.TemporaryDirectory() as tmp:
        program = ROOT / "spec" / "conformance" / SAMPLES[vendor] / "program.vecDSL"
        text = program.read_text(encoding="utf-8")
        text = re.sub(r"^targets\s*\[[^\]]*\]\s*$", f"targets [ {vendor} ]", text, flags=re.M)
        source = Path(tmp) / "program.vecDSL"
        source.write_text(text, encoding="utf-8")
        subprocess.run(["java", "-jar", jar, "gen", str(source), "--target", vendor, "--lang", "java", "-o", tmp],
                       check=True, capture_output=True)
        found = sorted(Path(tmp, vendor, "java").rglob(f"{VENDORS[vendor]}Runtime.java"))
        if not found:
            raise SystemExit(f"{vendor}: vecdsl gen wrote no {VENDORS[vendor]}Runtime.java")
        content = found[0].read_text(encoding="utf-8")
    return PACKAGE.sub(f"package {driver_package(vendor)};", content, count=1)


# the OpenSearch runtime calls the shared result-shape module
# Shapes (rendered from generator/common/shapes/java/Shapes.java.template into the program's package, like the runtime),
# so the OpenSearch driver ships it next to its runtime copy, checked here the same way (package line aside).
EXTRA_FILES = {"opensearch": [("common/shapes/java/Shapes.java.template", "Shapes.java")]}
# the Weaviate runtime calls Shapes as well
EXTRA_FILES["weaviate"] = [("common/shapes/java/Shapes.java.template", "Shapes.java")]
# the LanceDB and Vespa runtimes call Shapes as well
EXTRA_FILES["lancedb"] = [("common/shapes/java/Shapes.java.template", "Shapes.java")]
EXTRA_FILES["vespa"] = [("common/shapes/java/Shapes.java.template", "Shapes.java")]
# the Milvus runtime calls Shapes as well
EXTRA_FILES["milvus"] = [("common/shapes/java/Shapes.java.template", "Shapes.java")]
# the Elasticsearch and Qdrant runtimes call Shapes as well
EXTRA_FILES["elasticsearch"] = [("common/shapes/java/Shapes.java.template", "Shapes.java")]
EXTRA_FILES["qdrant"] = [("common/shapes/java/Shapes.java.template", "Shapes.java")]


def extra_differences(args: argparse.Namespace) -> int:
    """Check (or write) the extra generated files of EXTRA_FILES; the number of differences."""
    differences = 0
    for vendor, files in sorted(EXTRA_FILES.items()):
        if vendor not in VENDORS:
            continue
        for template, name in files:
            path = shipped_path(vendor).with_name(name)
            if args.jar:
                with tempfile.TemporaryDirectory() as tmp:
                    program = ROOT / "spec" / "conformance" / SAMPLES[vendor] / "program.vecDSL"
                    text = re.sub(r"^targets\s*\[[^\]]*\]\s*$", f"targets [ {vendor} ]",
                                  program.read_text(encoding="utf-8"), flags=re.M)
                    source = Path(tmp) / "program.vecDSL"
                    source.write_text(text, encoding="utf-8")
                    subprocess.run(["java", "-jar", args.jar, "gen", str(source), "--target", vendor, "--lang", "java",
                                    "-o", tmp], check=True, capture_output=True)
                    found = sorted(Path(tmp, vendor, "java").rglob(name))
                    if not found:
                        raise SystemExit(f"{vendor}: vecdsl gen wrote no {name}")
                    expected = PACKAGE.sub(f"package {driver_package(vendor)};",
                                           found[0].read_text(encoding="utf-8"), count=1)
            else:
                body = (GENERATORS / template).read_text(encoding="utf-8")
                expected = body.replace("{{java.package}}", driver_package(vendor))
            shipped = path.read_bytes().decode("utf-8") if path.is_file() else None
            if shipped == expected:
                print(f"{vendor}: the shipped {name} equals the generated one ({path.relative_to(ROOT).as_posix()})")
                continue
            if args.write and not args.jar and not args.check:
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(expected.encode("utf-8"))
                print(f"{vendor}: {path.relative_to(ROOT).as_posix()} written")
                continue
            differences += 1
            print(f"{vendor}: the shipped {name} differs from the generated one ({path.relative_to(ROOT).as_posix()})")
    return differences


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--check", action="store_true", help="check only (the default; for CI)")
    parser.add_argument("--write", action="store_true", help="write the rendered runtime into each driver")
    parser.add_argument("--jar", help="compare with what `vecdsl gen` of this jar writes")
    args = parser.parse_args(argv)
    differences = 0
    for vendor in sorted(VENDORS):
        path = shipped_path(vendor)
        expected = generated(vendor, args.jar) if args.jar else rendered(vendor)
        shipped = path.read_bytes().decode("utf-8") if path.is_file() else None
        if shipped == expected:
            print(f"{vendor}: the shipped runtime equals the generated one ({path.relative_to(ROOT).as_posix()})")
            continue
        if args.write and not args.jar and not args.check:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(expected.encode("utf-8"))
            print(f"{vendor}: {path.relative_to(ROOT).as_posix()} written")
            continue
        differences += 1
        print(f"{vendor}: the shipped runtime differs from the generated one ({path.relative_to(ROOT).as_posix()})")
    differences += extra_differences(args)
    # The shared result-shape module the MongoDB runtime calls ships
    # beside it (generator/common/shapes/java/Shapes.java.template, whose only placeholder is the package line)
    for vendor in sorted(v for v in ("mongodb",) if v in VENDORS):
        path = shipped_path(vendor).with_name("Shapes.java")
        template = (GENERATORS / "common" / "shapes" / "java" / "Shapes.java.template").read_text(encoding="utf-8")
        expected = template.replace("{{java.package}}", driver_package(vendor))
        shipped = path.read_bytes().decode("utf-8") if path.is_file() else None
        if shipped == expected:
            print(f"{vendor}: the shipped Shapes.java equals the generated one ({path.relative_to(ROOT).as_posix()})")
            continue
        if args.write and not args.jar and not args.check:
            path.write_bytes(expected.encode("utf-8"))
            print(f"{vendor}: {path.relative_to(ROOT).as_posix()} written")
            continue
        differences += 1
        print(f"{vendor}: the shipped Shapes.java differs from the generated one ({path.relative_to(ROOT).as_posix()})")
    return 1 if differences else 0


if __name__ == "__main__":
    sys.exit(main())
