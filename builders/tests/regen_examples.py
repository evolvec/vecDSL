"""Regenerate builders/python/examples/samples/*.py: the 28 samples as builder code (ir2builder, style short).

    python builders/tests/regen_examples.py [--check]

Needs the toolchain (VECDSL_CLI_JAR or vecdsl-cli/target/vecdsl-cli.jar) for `vecdsl ir --export`.
"""

from __future__ import annotations

import json
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

from conftest import EXAMPLES, SAMPLES, jar, java  # noqa: E402
from vecdsl_builder import ir2builder  # noqa: E402


def main() -> int:
    check = "--check" in sys.argv[1:]
    j, exe = jar(), java()
    if j is None or exe is None:
        print("the toolchain is needed: VECDSL_CLI_JAR and Java 21")
        return 2
    stale = []
    with tempfile.TemporaryDirectory() as out:
        subprocess.run([exe, "-jar", str(j), "ir", "--export", str(SAMPLES), out], check=True, capture_output=True)
        for path in sorted(Path(out).glob("*.json")):
            name = path.stem
            source = ir2builder.to_source(json.loads(path.read_text(encoding="utf-8")), style="short",
                                          title=f"{name}: org.ftn.vecDSL.tests/samples/{name}.vecDSL as builder code")
            target = EXAMPLES / f"{name}.py"
            if not target.exists() or target.read_text(encoding="utf-8") != source:
                stale.append(name)
                if not check:
                    target.parent.mkdir(parents=True, exist_ok=True)
                    target.write_text(source, encoding="utf-8", newline="\n")
    print(f"{'out of date' if check else 'written'}: {len(stale)} of 28" + (f" ({', '.join(stale)})" if stale else ""))
    return 1 if check and stale else 0


if __name__ == "__main__":
    sys.exit(main())
