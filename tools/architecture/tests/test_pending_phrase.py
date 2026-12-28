"""ARCH-PENDING-PHRASE: the phrase "has no <Vendor> mapping yet" only in vendors with pending rows."""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))

from archcheck import pending_phrase  # noqa: E402

REPO = HERE.parents[2]


def tree(root: Path, pending: dict[str, int], sources: dict[str, str]) -> None:
    index = root / pending_phrase.INDEX
    index.mkdir(parents=True)
    for vendor, n in pending.items():
        rows = [{"construct": f"c{i}", "pending": "construct"} for i in range(n)] + [{"construct": "x", "pending": "part"}]
        (index / f"{vendor}.json").write_text(json.dumps({"vendor": vendor, "constructs": rows}), encoding="utf-8", newline="")
    for name, text in sources.items():
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8", newline="")


class PendingPhraseTest(unittest.TestCase):

    def test_the_phrase_is_allowed_only_in_a_vendor_with_pending_rows(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            generator = "org.ftn.vecDSL/src/org/ftn/vecDSL/generator"
            tree(root, {"vespa": 2, "redis": 0}, {
                f"{generator}/vespa/VespaSchema.xtend": "throw Unsupported.of('x has no Vespa mapping yet')\n",
                f"{generator}/redis/RedisSchema.xtend": "throw Unsupported.of('y; has no Redis mapping yet (z)')\n",
                f"{generator}/redis/COVERAGE.md": "| a | b | no mapping yet |\n",
                "vdbc-python/drivers/redis/src/vecdsl_redis_runtime.py": "# not generated for Redis by vecDSL 2.0\n"})
            pending, allowed, violations = pending_phrase.check(root)
            self.assertEqual({"vespa": 2, "redis": 0}, pending)
            self.assertEqual(["vespa"], [o.vendor for o in allowed])
            self.assertEqual([(f"{generator}/redis/RedisSchema.xtend", 1)], [(o.file, o.line) for o in violations])

    def test_with_no_pending_row_the_phrase_is_nowhere(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            tree(root, {"vespa": 0}, {"org.ftn.vecDSL/xtend-gen/org/ftn/vecDSL/generator/vespa/VespaSchema.java":
                                      'throw Unsupported.of("x has no Vespa mapping yet");\n'})
            _, allowed, violations = pending_phrase.check(root)
            self.assertEqual([], allowed)
            self.assertEqual(1, len(violations))

    def test_a_row_pending_in_part_and_its_words_in_a_source_are_violations(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            generator = "org.ftn.vecDSL/src/org/ftn/vecDSL/generator"
            tree(root, {"vespa": 0, "redis": 1}, {
                f"{generator}/vespa/VespaSchema.xtend": "// auto-id: generation pending\n",
                f"{generator}/vespa/COVERAGE.md": "| a | auto-id: generation pending |\n",
                f"{generator}/redis/RedisSchema.xtend": "throw Unsupported.of('auto-id; not generated for Redis by vecDSL 2.0')\n"})
            rows, sources = pending_phrase.check_parts(root)
            self.assertEqual([("redis", "x"), ("vespa", "x")], rows)
            self.assertEqual([(f"{generator}/vespa/VespaSchema.xtend", 1)], [(o.file, o.line) for o in sources])

    def test_the_repository(self) -> None:
        """The tree itself: no violation."""
        _, _, violations = pending_phrase.check(REPO)
        self.assertEqual([], [f"{o.file}:{o.line}" for o in violations])
        rows, sources = pending_phrase.check_parts(REPO)
        self.assertEqual([], rows)
        self.assertEqual([], [f"{o.file}:{o.line}" for o in sources])


if __name__ == "__main__":
    unittest.main()
