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

    def test_a_call_like_the_python_one_is_written_out(self):
        for python, text, host, expected in (
                ("per operation; `rename_it`", "same; `renameIt`", "java", "per operation; `renameIt`"),
                ("`rt.drop_it` (by_query)", "`rt.drop_it` (by_query) (same in camelCase)", "typescript", "`rt.dropIt` (by_query)"),
                ("`rt.drop_it`", "`rt.drop_it` (same in camelCase) (same in camelCase)", "java", "`dropIt`"),
                ("`each(max(m) ...)`", "`each(max(m) ...)` (same YQL) (same YQL)", "java", "`each(max(m) ...)`"),
                ("`g={}`", "`g={}` (same YQL, `g: {}`) (same YQL, `\"g\", args()`)", "java", "`g={}` (`\"g\", args()`)"),
                ("`rt.create_it` (its language)", "`createIt` (same)", "java", "`createIt` (its language)"),
                ("`rt.count`", "`count`", "java", "`count`")):
            self.assertEqual(build_site.host_call({"python": python, host: text}, host), expected)

    def test_the_first_sentence_ends_outside_parentheses(self):
        self.assertEqual(build_site.first_sentence("Server 1.2 (pinned. See `a. b`), Java 3.0. Rows follow."),
                         "Server 1.2 (pinned. See `a. b`), Java 3.0.")

    def test_the_versions_are_shown_without_remarks(self):
        for text, expected in (
                ("Server 1.2 (`a/b:1.2`, port 1), Java `x` 1.0 (gRPC; pins unchanged (all) on 2026-11-10: 1.0 is the latest tag). Rows.",
                 "Server 1.2, Java `x` 1.0."),
                ("DuckDB 2.0 (MIT) with vss (HNSW), embedded: no server (a file).", "DuckDB 2.0 with vss, embedded.")):
            self.assertEqual(build_site.versions(text), expected)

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


class Descriptions(unittest.TestCase):

    NAMES = ("Method Count", "Count.filter", "Delete.filter")

    def document(self, **changes):
        return {"constructs": {"Method Count": "Counts.", "Delete.filter": "Its own."}, "features": {"filter": "Keeps."},
                "words": {"where condition": ["*.filter"], "number": ["Method Count"], "where": ["Count.filter"]}, **changes}

    def test_a_clause_has_its_own_description_or_the_common_one(self):
        texts, words = build_site.described(self.NAMES, self.document())
        self.assertEqual(texts, {"Method Count": "Counts.", "Count.filter": "Keeps.", "Delete.filter": "Its own."})
        self.assertEqual(words, {"Method Count": "number", "Count.filter": "where condition", "Delete.filter": "where condition"})

    def test_missing_and_unknown_names_stop_the_build(self):
        for changes in ({"features": {}}, {"features": {"filter": "Keeps.", "limit": "Unused."}}, {"words": {"x": ["*.none"]}},
                        {"constructs": {"Method Count": "Counts.", "Method Gone": "Old."}}):
            with self.assertRaises(build_site.SiteError):
                build_site.described(self.NAMES, self.document(**changes))


class Code(unittest.TestCase):

    def test_what_a_first_run_needs(self):
        program = {"path": "x/python/shop.py", "content": f"{code_index.GENERATED} shop"}
        compose = {"path": "x/docker-compose.yml", "content": "A: ${X_PASSWORD:?set it}\nB: ${X_API_KEY:-local}\nC: ${X_PORT:-1}\nD: ${X_PASSWORD:?set it}"}
        self.assertEqual(code_index.start([program, compose], "x_demo.vecDSL"),
                         {"sample": "x_demo.vecDSL", "server": True, "variables": {"X_PASSWORD": "", "X_API_KEY": "local"}, "program": "shop.py"})
        self.assertEqual(code_index.start([program], "x_demo.vecDSL")["server"], False)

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

    def test_code_with_and_without_the_runtime_module(self):
        offered = "    public static Map<String, Object> args(Object... pairs) {\n    private static int hidden(int n) {\n"
        methods = set(code_index.JAVA_STATIC.findall(offered))
        self.assertEqual(methods, {"args"})
        for host, code, expected in (
                ("python", "def one(self):\n    return rt.count(self.client)", True),
                ("python", "def one(self):\n    self.client.flush(collection_name=\"start.\")", False),
                ("typescript", "async one() {\n  return rt.count(this.client);\n}", True),
                ("java", "public long one() {\n    return QdrantRuntime.count(client);\n}", True),
                ("java", "public long one() {\n    return count(args(1));\n}", True),
                ("java", "public void args() {\n    client.args(hidden(1));\n}", False)):
            self.assertEqual(code_index.uses_runtime(code, host, methods), expected, code)

    def test_the_header_names_what_the_program_calls(self):
        for text, expected in (
                ("Target: Qdrant 1.20.0 through qdrant-client>=1.20.0,<1.21, Python >= 3.10.", "through qdrant-client>=1.20.0,<1.21"),
                (" * Target: Vespa 8.7 over HTTP with java.net.http and Gson 2.14.0, Java >= 17.",
                 "over HTTP with java.net.http and Gson 2.14.0")):
            self.assertEqual(code_index.client(text, "a.vecDSL", "python"), expected)

    def test_an_extension_is_an_example_for_its_own_engine_only(self):
        text = "count in a extension redis { ef_runtime = 10 }"
        self.assertTrue(code_index.shows("Count.extensions", text, "redis"))
        self.assertFalse(code_index.shows("Count.extensions", text, "qdrant"))
        self.assertTrue(code_index.shows("Method Count", text, "qdrant"))


if __name__ == "__main__":
    unittest.main()
