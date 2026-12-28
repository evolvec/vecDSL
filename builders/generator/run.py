"""Builder generator entry point. Run from the repository root; no network.

    python builders/generator/run.py python [--check]     the Python node layer of vecdsl_builder
    python builders/generator/run.py naming [--check]     builders/NAMING.md, the naming map of the three hosts
    python builders/generator/run.py typescript [--check] the node layer of @vecdsl/builder (builders/typescript)
    python builders/generator/run.py java [--check]       the node layer of the Java builder (builders/java)
    python builders/generator/run.py spikes [--check]     the TypeScript and Java spike sources (five $defs)
    python builders/generator/run.py all [--check]        the five above
    python builders/generator/run.py report               coverage of the $defs and every gap, as JSON

`--check` writes nothing and exits 1 when a file on disk differs from what the generator would write. Writing twice
gives byte-equal files (the CI job and the TCK test that).
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

from vecdsl_buildergen import emit_java, emit_python, emit_typescript, model, naming_table  # noqa: E402

ROOT = HERE.parent.parent
SCHEMA = "spec/ir/vecdsl-ir-1.1.schema.json"
GRAMMAR = "spec/GRAMMAR.md"
PACKAGE = ROOT / "builders/python/src/vecdsl_builder"


def outputs(target: str, m: model.Model) -> dict[Path, bytes]:
    files: dict[Path, bytes] = {}
    if target in ("python", "all"):
        files[PACKAGE / "_enums.py"] = emit_python.emit_enums(m, SCHEMA, GRAMMAR).encode()
        files[PACKAGE / "_nodes.py"] = emit_python.emit_nodes(m, SCHEMA, GRAMMAR).encode()
        files[PACKAGE / "_schema/vecdsl-ir.schema.json"] = (ROOT / SCHEMA).read_bytes()
    if target in ("naming", "all"):
        files[ROOT / "builders/NAMING.md"] = naming_table.emit(m, SCHEMA).encode()
    if target in ("typescript", "all"):
        files[ROOT / "builders/typescript/src/nodes.ts"] = emit_typescript.emit_package(m, SCHEMA, GRAMMAR).encode()
    if target in ("java", "all"):
        files.update({ROOT / "builders" / k: v.encode() for k, v in emit_java.emit_package(m, SCHEMA, GRAMMAR).items()})
    if target in ("spikes", "all"):
        files.update({ROOT / "builders/spikes" / k: v.encode() for k, v in emit_typescript.emit(m).items()})
        files.update({ROOT / "builders/spikes" / k: v.encode() for k, v in emit_java.emit(m).items()})
    return files


def report(m: model.Model) -> dict[str, object]:
    return {
        "schema": SCHEMA,
        "irVersion": m.ir_version,
        "defs": m.defs_total,
        "covered": m.covered,
        "enumerations": len(m.enums),
        "nodeClasses": len([n for n in m.nodes if n.tag]),
        "documentTypes": [n.name for n in m.nodes if not n.tag],
        "unions": len(m.unions),
        "requiredFields": sum(1 for n in m.nodes for p in n.props if p.required),
        "classesWithRequiredFields": len([n for n in m.nodes if any(p.required for p in n.props)]),
        "normOmitted": m.omitted_norm,
        "gaps": [{"where": g.where, "what": g.what} for g in m.gaps],
        "hosts": hosts(m),
    }


def hosts(m: model.Model) -> dict[str, int]:
    """Per host, how many $defs the package emitter writes a declaration for (BUILDERS.md, section 10)."""
    java_files = [k for k in emit_java.emit_package(m, SCHEMA, GRAMMAR) if not k.endswith("/Schema.java")]
    return {"python": m.covered, "typescript": emit_typescript.emitted_defs(m), "java": len(java_files)}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("target", choices=["python", "naming", "typescript", "java", "spikes", "all", "report"])
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args(argv)
    m = model.load(ROOT / SCHEMA, ROOT / GRAMMAR)
    info = report(m)
    if args.target == "report":
        print(json.dumps(info, indent=2))
        return 0 if not m.gaps else 1
    stale = []
    for path, data in sorted(outputs(args.target, m).items()):
        current = path.read_bytes() if path.exists() else None
        if current == data:
            continue
        stale.append(path.relative_to(ROOT).as_posix())
        if not args.check:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(data)
    verb = "out of date" if args.check else "written"
    for name in stale:
        print(f"{verb}: {name}")
    print(f"$defs covered: {info['covered']} of {info['defs']}; gaps: {len(m.gaps)}")
    host_counts = info["hosts"]
    assert isinstance(host_counts, dict)
    print("per host: " + ", ".join(f"{host} {count} of {info['defs']}" for host, count in host_counts.items()))
    for gap in m.gaps:
        print(f"gap: {gap.where}: {gap.what}")
    if args.check and stale:
        print(f"{len(stale)} generated file(s) {verb}; run: python builders/generator/run.py {args.target}")
        return 1
    if args.check:
        print("generated files up to date")
    return 1 if m.gaps else 0


if __name__ == "__main__":
    sys.exit(main())
