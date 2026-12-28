#!/usr/bin/env python3
"""Check (or write) the runtime library each Python driver ships against the one the toolchain generates.

Every driver folder with a pyproject.toml (chroma, duckdb, elasticsearch, lancedb, milvus, mongodb, opensearch, oracledb,
pgvector, pinecone, qdrant, redis, vespa, weaviate: all fourteen) ships `vecdsl_<vendor>_runtime.py` byte for byte as `vecdsl gen --target <vendor> --lang python`
writes it, and the core refuses to load a generated program whose runtime differs from the installed one (SPEC 9.1).
The generator renders the file from `org.ftn.vecDSL/.../generator/<vendor>/python/vecdsl_<vendor>_runtime.py` with the
`{{key}}` placeholders of `<vendor>.properties`; this tool renders it the same way, or, with `--jar`, takes it from
`vecdsl gen` itself. A target whose runtime imports the shared result-shape module (mongodb, opensearch) ships
`vecdsl_shapes.py` as well, which the generator copies from `generator/common/shapes/python/` unchanged; it is
checked the same way.

Usage (from the repository root):
  python vdbc-python/drivers/tools/sync_runtime.py                 # check every driver; exit 1 on a difference
  python vdbc-python/drivers/tools/sync_runtime.py --write         # copy the rendered files into the drivers
  python vdbc-python/drivers/tools/sync_runtime.py --jar vecdsl-cli/target/vecdsl-cli.jar   # compare with vecdsl gen
"""

from __future__ import annotations

import argparse
import re
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
DRIVERS = ROOT / "vdbc-python" / "drivers"
GENERATORS = ROOT / "org.ftn.vecDSL" / "src" / "org" / "ftn" / "vecDSL" / "generator"
SAMPLES = {"chroma": "chroma_demo", "duckdb": "duckdb_demo", "elasticsearch": "elasticsearch_demo",
           "lancedb": "lancedb_demo", "milvus": "milvus_demo", "mongodb": "mongodb_demo", "opensearch": "opensearch_demo",
           "oracledb": "oracledb_demo", "pgvector": "pgvector_demo", "pinecone": "pinecone_demo", "qdrant": "qdrant_demo",
           "redis": "redis_demo", "vespa": "vespa_demo", "weaviate": "weaviate_demo"}
SHAPES = ("mongodb", "opensearch", "weaviate", "milvus", "lancedb", "vespa", "elasticsearch", "qdrant")
"""The drivers whose runtime imports `vecdsl_shapes` (the generated module holds it next to the runtime)."""


def _shapes() -> str:
    return (GENERATORS / "common" / "shapes" / "python" / "vecdsl_shapes.py").read_text(encoding="utf-8")


def files(vendor: str) -> list[str]:
    """The support files the driver ships: its runtime, and the shared result-shape module where its runtime imports it."""
    return [f"vecdsl_{vendor}_runtime.py"] + (["vecdsl_shapes.py"] if vendor in SHAPES else [])


def rendered(vendor: str, name: str | None = None) -> str:
    if name == "vecdsl_shapes.py":
        return _shapes()
    folder = GENERATORS / vendor
    template = (folder / "python" / f"vecdsl_{vendor}_runtime.py").read_text(encoding="utf-8")
    properties = dict(re.findall(r"^([\w.]+)\s*=\s*(.*?)\s*$", (folder / f"{vendor}.properties").read_text(
        encoding="utf-8"), re.M))
    return re.sub(r"\{\{([\w.]+)\}\}", lambda m: properties[m.group(1)], template)


def generated(vendor: str, jar: str, name: str | None = None) -> str:
    with tempfile.TemporaryDirectory() as tmp:
        program = ROOT / "spec" / "conformance" / SAMPLES[vendor] / "program.vecDSL"
        subprocess.run(["java", "-jar", jar, "gen", str(program), "--target", vendor, "--lang", "python", "-o", tmp],
                       check=True, capture_output=True)
        return (Path(tmp) / vendor / "python" / (name or f"vecdsl_{vendor}_runtime.py")).read_text(encoding="utf-8")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--write", action="store_true", help="copy the rendered runtime into each driver")
    parser.add_argument("--jar", help="compare with what `vecdsl gen` of this jar writes")
    args = parser.parse_args(argv)
    differences = 0
    for vendor in sorted(p.name for p in DRIVERS.iterdir() if (p / "pyproject.toml").is_file()):
        for name in files(vendor):
            what = "runtime" if name.endswith("_runtime.py") else "result-shape module"
            shipped_path = DRIVERS / vendor / "src" / name
            expected = generated(vendor, args.jar, name) if args.jar else rendered(vendor, name)
            shipped = shipped_path.read_text(encoding="utf-8") if shipped_path.is_file() else None
            if shipped == expected:
                print(f"{vendor}: the shipped {what} equals the generated one")
                continue
            if args.write and not args.jar:
                shipped_path.write_text(expected, encoding="utf-8", newline="\n")
                print(f"{vendor}: {name} written")
                continue
            differences += 1
            print(f"{vendor}: the shipped {what} differs from the generated one")
    return 1 if differences else 0


if __name__ == "__main__":
    sys.exit(main())
