"""Honest test columns for the coverage scripts: which sample or outside-sample statements exercise a construct.

A native or concealed method feature row is exercised by a test when one of the test's statements of the row's class writes the
feature's keyword (keyword scan, sample_scan.py). The coverage scripts call honest() for every such row.
"""
import json
import os
import re
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import sample_scan  # noqa: E402

NONE = "none: no statement of this class writes the clause yet"  # as the matrices write it


def outside_statements(test_source):
    """The statements of generatesConstructsOutsideTheRunnableSample, from the Java source of a coverage test."""
    block = re.search(r'generatesConstructsOutsideTheRunnableSample\(\).*?String\.join\("\\n",(.*?)\)\)\.get\(CASES\)', test_source, re.S).group(1)
    joined = re.sub(r'"\s*\+\s*"', "", block)
    return "\n".join(json.loads('"' + text + '"') for text in re.findall(r'"((?:[^"\\]|\\.)*)"', joined) if text)


def exercising(root, vendor, coverage_test, full, demo, outside):
    """Test name -> construct ids that the test's statements exercise."""
    root = Path(root)
    grammar = sample_scan.Grammar(root / "org.ftn.vecDSL/src/org/ftn/vecDSL/VecDSL.xtext")
    methods = [name for name in grammar.info if grammar.opening(name)]
    source = (root / "org.ftn.vecDSL.tests/src/org/ftn/vecDSL/tests" / f"{coverage_test}.java").read_text(encoding="utf-8")
    with tempfile.NamedTemporaryFile("w", suffix=".vecDSL", delete=False, encoding="utf-8") as handle:
        handle.write(outside_statements(source))
    samples = root / "org.ftn.vecDSL.tests/samples"
    sources = {full: samples / f"{vendor}_full.vecDSL", demo: samples / f"{vendor}_demo.vecDSL", outside: Path(handle.name)}
    try:
        return {name: sample_scan.scan(grammar, path, methods, [], []) for name, path in sources.items()}
    finally:
        os.unlink(handle.name)


def honest(key, entry, found, order, claims):
    """The row with a test that exercises it: the named test if it does, else the first of order that does, else NONE.
    claims: the test names that claim to exercise rows (sample and outside-sample tests, and the mapping-only test)."""
    if entry["status"] not in ("native", "concealed") or entry["test"] not in claims:
        return entry
    if key in found.get(entry["test"], {}):
        return entry
    for name in order:
        if key in found[name]:
            return dict(entry, test=name)
    return dict(entry, test=NONE)
