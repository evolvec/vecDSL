"""Writes (or, with --check, compares) the expected JSON of every fixture of fixtures/embedding (EMBEDDING.md, 7).

The expected files are reviewed by hand when written; the extension's tests read the same files.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src"))

from vecdsl_lint.check import read_host_file  # noqa: E402
from vecdsl_lint.extract import extract, host_of  # noqa: E402

FIXTURES = Path(__file__).resolve().parents[2] / "fixtures" / "embedding"


def expected(path: Path) -> dict[str, object]:
    extraction = extract(read_host_file(path), path)
    fragments = []
    for fragment in extraction.fragments:
        start, end = fragment.literal_positions()
        fragments.append({
            "form": fragment.form.value, "start": list(start), "end": list(end), "text": fragment.text,
            "checked": fragment.checked,
            "interpolations": [list(p) for p in fragment.interpolation_positions()],
            "runs": fragment.runs(),
        })
        if fragment.suppressed:
            fragments[-1]["suppressed"] = True
    findings = [{"code": f.code, "line": f.line, "column": f.column} for f in extraction.findings
                if f.code in ("VL000", "VL002")]
    return {"host": host_of(path), "fragments": fragments, "findings": findings}


def fixtures() -> list[Path]:
    return sorted(p for p in FIXTURES.rglob("*") if p.is_file() and not p.name.endswith(".expected.json"))


def main() -> int:
    check = "--check" in sys.argv
    status = 0
    for path in fixtures():
        target = path.with_name(path.name + ".expected.json")
        text = json.dumps(expected(path), indent=1, ensure_ascii=False) + "\n"
        if check:
            if not target.exists() or target.read_text(encoding="utf-8") != text:
                print(f"differs: {target}")
                status = 1
        else:
            target.write_text(text, encoding="utf-8", newline="\n")
            print(f"wrote {target.relative_to(FIXTURES)}")
    return status


if __name__ == "__main__":
    sys.exit(main())
