#!/usr/bin/env python3
"""Tests of the Capability Matrix scripts: the wording of the pages, the matrix document and what the checker finds."""

import importlib.util
import json
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent


def module(name):
    specification = importlib.util.spec_from_file_location(name, HERE / f"{name}.py")
    loaded = importlib.util.module_from_spec(specification)
    sys.modules[name] = loaded
    specification.loader.exec_module(loaded)
    return loaded


build_site, code_index, check_agreement = module("build_site"), module("code_index"), module("check_agreement")


class Wording(unittest.TestCase):

    def test_numbers_of_decisions_are_spelled_out(self):
        for text, expected in (
                ("the pgvector meaning (D8); unrounded", "the pgvector meaning; unrounded"),
                ("rrf on the server (k + 1, D3); weighted", "rrf on the server (k + 1); weighted"),
                ("converted to D3's similarity", "converted to the canonical similarity"),
                ("with the D3 score", "with the canonical score"),
                ("D3 fusion in one statement", "vecDSL's fusion in one statement")):
            self.assertEqual(build_site.reworded(text), expected)

    def test_the_first_sentence_ends_outside_parentheses(self):
        self.assertEqual(build_site.first_sentence("Server 1.2 (pinned. See `a. b`), Java 3.0. Rows follow."),
                         "Server 1.2 (pinned. See `a. b`), Java 3.0.")

    def test_a_cut_reason_gives_way_to_the_whole_note(self):
        self.assertEqual(build_site.explanation({"reason": "one ...", "notes": "one two"}), ("one two", ""))
        self.assertEqual(build_site.explanation({"reason": "one", "notes": "two"}), ("one", "two"))


class Matrix(unittest.TestCase):

    def setUp(self):
        def row(status, pending="none"):
            return {"status": status, "pending": pending}
        self.data = {"one": {"entries": {"A": row("native"), "B": row("concealed", "part")}},
                     "two": {"entries": {"A": row("native", "construct")}}}
        self.document = build_site.matrix_document(self.data, [(2, "Query statements", ["A", "B"])])

    def test_a_cell_is_one_character(self):
        self.assertEqual(self.document["cells"], {"one": "05", "two": "8-"})

    def test_the_checker_reads_what_the_site_writes(self):
        page = f'<script type="application/json" id="matrix">{json.dumps(self.document)}</script>'
        cells = check_agreement.embedded(page)
        expected = {("one", "A"): "native", ("one", "B"): "concealed", ("two", "A"): "pending"}
        self.assertEqual(cells, expected)
        self.assertEqual(check_agreement.differences("index.html", cells, expected), [])
        found = check_agreement.differences("index.html", cells, {**expected, ("one", "A"): "unsupported"})
        self.assertEqual(found, ["index.html: one A shows native, vecdsl coverage unsupported"])

    def test_releases_are_sorted_by_number(self):
        with tempfile.TemporaryDirectory() as folder:
            releases = Path(folder) / build_site.RELEASES
            releases.mkdir(parents=True)
            for tag in ("v2.9.0", "v2.10.0", "v2.0.0"):
                (releases / f"{tag}.json").write_text(json.dumps({"version": tag}), encoding="utf-8", newline="\n")
            history = build_site.releases(build_site.Inputs(Path(folder)))
        self.assertEqual([release["version"] for release in history], ["v2.10.0", "v2.9.0", "v2.0.0"])


class Code(unittest.TestCase):

    def test_a_statement_ends_before_the_next_one_and_its_comment(self):
        lines = ["one: count in a", "", "// the second", "two: count in b {", "}", ""]
        self.assertEqual(code_index.source(lines, 1, 4), ("one: count in a", 1))
        self.assertEqual(code_index.source(lines, 4, None), ("two: count in b {\n}", 5))

    def test_the_method_of_a_statement_is_found_in_each_language(self):
        self.assertEqual(code_index.snake("createProducts2D"), "create_products2_d")
        python = "class P:\n    def by_id(self):\n        return 1\n\n    def other(self):\n        return 2\n"
        self.assertEqual(code_index.python_functions(python)["by_id"], (2, "def by_id(self):\n    return 1"))
        script = "export class P {\n  async byId() {\n    if (a) {\n    }\n  }\n}\n"
        self.assertEqual(code_index.brace_functions(script)["byId"], (2, "async byId() {\n  if (a) {\n  }\n}"))
        java = "public class P {\n    public List<Map<String, Object>> byId(int n) {\n        return n;\n    }\n}\n"
        self.assertEqual(code_index.brace_functions(java)["byId"],
                         (2, "public List<Map<String, Object>> byId(int n) {\n    return n;\n}"))

    def test_an_extension_is_an_example_for_its_own_engine_only(self):
        text = "count in a extension redis { ef_runtime = 10 }"
        self.assertTrue(code_index.shows("Count.extensions", text, "redis"))
        self.assertFalse(code_index.shows("Count.extensions", text, "qdrant"))
        self.assertTrue(code_index.shows("Method Count", text, "qdrant"))


if __name__ == "__main__":
    unittest.main()
