#!/usr/bin/env python3
"""Re-derive the committed Python recording of an introspection statement under D32, without a server.

D32 changes the value of `await index` and `describe` on Milvus from the SDK's answer to the canonical keys of SPEC 9.3
plus a "vendor" member holding that answer. The recording of milvus_full (Python host) already holds the answer, with
its volatile keys masked (rule 8, stable_describe), so the new value is computed, not recorded again:

    new value = stable_describe(target, {**view(old value), "vendor": old value})

where `view` is the shipped Python runtime's own function (vecdsl_milvus_runtime.index_view and describe_view, D32),
applied to the old value with its masked counts and state replaced by placeholders (they are masked again by
stable_describe, so the placeholder never reaches the file). Every other statement, and every other byte of the file,
is kept. The file is written in the kit's form (tcklib.common.dump), so a second run writes nothing.

Usage (from the repository root; needs pymilvus, which the runtime checks at import):
  python vdbc-tck/tools/rederive_d32.py --check   # exit 1 if a recording would change; prints the statements
  python vdbc-tck/tools/rederive_d32.py           # write the re-derived recordings
"""

from __future__ import annotations

import argparse
import importlib.util
import json
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "vdbc-tck"))
from tcklib.common import dump  # noqa: E402
from tcklib.compare import VOLATILE, stable_describe  # noqa: E402

RECORDINGS = {"milvus": ["milvus_full"]}
"""Per target with a D32 runtime, the samples whose recording holds an introspection statement (expected/*/<target>)."""
CONSTRUCTS = ("Method Describe", "Method AwaitIndex")
COUNTS = ("total_rows", "indexed_rows", "pending_index_rows")


def runtime(target: str) -> Any:
    path = ROOT / "vdbc-python" / "drivers" / target / "src" / f"vecdsl_{target}_runtime.py"
    spec = importlib.util.spec_from_file_location(f"vecdsl_{target}_runtime", path)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


def unmask(value: Any) -> Any:
    """The old value with its masked keys as placeholders the view can read (counts 0, state Finished)."""
    if isinstance(value, dict):
        return {k: (0 if k in COUNTS else "Finished") if v == VOLATILE and (k in COUNTS or k == "state") else unmask(v)
                for k, v in value.items()}
    if isinstance(value, list):
        return [unmask(v) for v in value]
    return value


def rederive(target: str, module: Any, construct: str, old: Any) -> Any:
    if isinstance(old, dict) and "vendor" in old:
        return old  # already D32: idempotent
    plain = unmask(old)
    if construct == "Method AwaitIndex":
        new = {**module.index_view(plain), "vendor": old}
    else:
        new = module.describe_view(plain)
        new["vendor"] = old
    return stable_describe(target, json.loads(json.dumps(new)))


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--check", action="store_true")
    options = parser.parse_args()
    changed = 0
    for target, samples in RECORDINGS.items():
        module = runtime(target)
        for sample in samples:
            path = ROOT / "vdbc-tck" / "expected" / sample / target / "results.json"
            text = path.read_text(encoding="utf-8")
            document = json.loads(text)
            for statement in document.get("statements", []):
                if statement.get("construct") in CONSTRUCTS and "value" in statement:
                    new = rederive(target, module, statement["construct"], statement["value"])
                    if new != statement["value"]:
                        print(f"{sample}/{target}: statement {statement.get('index')} {statement.get('label')} "
                              f"({statement['construct']}): re-derived (D32)")
                        statement["value"] = new
            out = dump(document)
            if out != text:
                changed += 1
                if not options.check:
                    path.write_text(out, encoding="utf-8", newline="\n")
                    print(f"written {path.relative_to(ROOT).as_posix()}")
    print(f"rederive_d32: {changed} recording(s) {'would change' if options.check else 'written'}")
    return 1 if options.check and changed else 0


if __name__ == "__main__":
    sys.exit(main())
