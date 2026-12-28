"""Cross-check: the extension's TypeScript detection (vscode-vecdsl/src/embedded) against vecdsl-lint on the 444
host files of the round trip (tests/roundtrip.py). Run after `npm test` in vscode-vecdsl, which compiles to out-test.

    python vecdsl-lint/tests/tools/crosscheck_extension.py

Prints the number of host files compared; exit 1 at the first difference in form, text or runs.
"""

from __future__ import annotations

import json
import subprocess
import sys
import tempfile
from pathlib import Path

TESTS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(TESTS.parent / "src"))
sys.path.insert(0, str(TESTS))

from roundtrip import all_forms, corpus, read_program, wrap  # noqa: E402

from vecdsl_lint.extract import extract  # noqa: E402

DETECT = TESTS.parents[1] / "vscode-vecdsl" / "out-test" / "src" / "embedded" / "detect.js"
NODE = r"""
const { extract } = require(process.argv[2]);
const fs = require('fs');
const out = [];
for (const [file, host] of JSON.parse(fs.readFileSync(process.argv[3], "utf8"))) {
  const result = extract(fs.readFileSync(file, 'utf8'), host);
  out.push(result.fragments.map((f) => ({ form: f.form, text: f.text, runs: f.runs() })));
}
fs.writeFileSync(process.argv[4], JSON.stringify(out));
"""


def main() -> int:
    if not DETECT.is_file():
        print(f"{DETECT} not found: run npm test in vscode-vecdsl first")
        return 2
    with tempfile.TemporaryDirectory() as folder:
        work = Path(folder)
        files = []
        expected = []
        for program in corpus():
            for form in all_forms():
                wrapped = wrap(read_program(program), form)
                path = work / f"{program.stem}--{form.name}{wrapped.suffix}"
                path.write_bytes(wrapped.text.encode("utf-8"))
                files.append([str(path), wrapped.host])
                fragments = extract(wrapped.text, path).fragments
                expected.append([{"form": f.form.value, "text": f.text, "runs": f.runs()} for f in fragments])
        (work / "files.json").write_text(json.dumps(files), encoding="utf-8")
        (work / "node.js").write_text(NODE, encoding="utf-8")
        subprocess.run(["node", str(work / "node.js"), str(DETECT), str(work / "files.json"), str(work / "out.json")],
                       check=True)
        actual = json.loads((work / "out.json").read_text(encoding="utf-8"))
    for (file, _), mine, theirs in zip(files, expected, actual):
        if mine != theirs:
            print(f"differs: {Path(file).name}")
            return 1
    print(f"crosscheck: {len(files)} host files, extension and vecdsl-lint agree on form, text and runs")
    return 0


if __name__ == "__main__":
    sys.exit(main())
