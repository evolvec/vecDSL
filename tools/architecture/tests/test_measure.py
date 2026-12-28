"""The lexer, the line counts, the cyclomatic complexity, the duplication measure, the core identity scan, the register,
the budget and the command."""

from __future__ import annotations

import contextlib
import io
import json
import shutil
import unittest
from pathlib import Path

from helpers import REPO, TOOL, make_repo

import check
from archcheck import core_identity, functions, lex, metrics, model, rules


class Lexer(unittest.TestCase):
    def test_comments_strings_templates_regex(self):
        text = ('const a = "x // not a comment"; // a comment\n'
                'const b = `t ${ c ? "y" : 1 } u`; /* block\nstill */ const d = /a\\/b[/]c/g;\n'
                "const e = 'it''s';\n")
        m = lex.scan(text, "ts")
        self.assertEqual(len(m.code), len(text))
        self.assertNotIn("comment", m.code)
        self.assertNotIn("not a", m.code)
        self.assertIn("c ?", m.code)  # code inside a template hole stays code
        self.assertEqual(m.code.count("\n"), text.count("\n"))
        self.assertIn("x // not a comment", [v for _, _, v in m.strings])
        self.assertIn("a\\/b[/]c", [v for _, _, v in m.strings])
        self.assertEqual(m.comment_lines, set())
        self.assertEqual(m.code_lines, {1, 2, 3, 4})

    def test_java_text_block_and_chars(self):
        text = 'String s = """\n  a "quoted" // x\n  """; char c = \'"\'; // tail\n'
        m = lex.scan(text, "java")
        self.assertNotIn("quoted", m.code)
        self.assertNotIn("tail", m.code)
        self.assertIn("char c", m.code)

    def test_division_is_not_a_regex(self):
        m = lex.scan("const x = a / b / c; const y = (d) / 2;\n", "ts")
        self.assertEqual(m.strings, [])


class Lines(unittest.TestCase):
    def test_python_docstrings_and_comments_do_not_count(self):
        text = '"""Module doc\nover two lines."""\n\nX = 1  # a comment\n"""attribute doc"""\n\n\ndef f(a):\n' \
               '    """Doc."""\n    # only a comment\n    return """not a\n    docstring"""\n'
        self.assertEqual([n for n, _ in metrics.python_code_lines(text)], [4, 8, 11, 12])

    def test_clike(self):
        text = "// head\n/** doc\n * more\n */\nclass A {\n\n  int x = 1; // tail\n}\n"
        self.assertEqual([n for n, _ in metrics.clike_code_lines(text, "java")], [5, 7, 8])


class Complexity(unittest.TestCase):
    def test_python(self):
        text = ("def f(a, b):\n    if a and b or a:\n        return [x for x in a if x]\n    elif b:\n        "
                "return 1 if a else 2\n    for i in a:\n        try:\n            pass\n        except Exception:\n"
                "            pass\n    return 0\n")
        path = Path(make_repo(("python",))) / "f.py"
        path.write_text(text)
        # 1 + if + (and, or: 2) + comprehension (for 1 + if 1) + elif + ifexp + for + except = 10
        self.assertEqual(metrics.complexity(path, "python"), [("f", 10)])

    def test_typescript(self):
        code = lex.scan("function f(a: number, b?: string): number {\n  if (a > 0 && b) return 1;\n"
                        "  const c = a ?? 0;\n  const d = a ? 1 : 2;\n  const e = b?.length;\n"
                        "  for (const x of [1]) { try { x; } catch { } }\n  switch (a) { case 1: break; case 2: break; }"
                        "\n  return c + d + (e ?? 0);\n}\nconst g = (x: number) => { return x || 1; };\n", "ts").code
        got = {f.name: f.complexity for f in functions.functions(code, "ts")}
        # f: if, &&, ??, ?:, for, catch, case, case, ?? = 9 -> 10; g: || -> 2
        self.assertEqual(got, {"f": 10, "g": 2})

    def test_java(self):
        code = lex.scan("class A {\n  int f(java.util.Map<String, ?> m, int a) {\n    if (a > 0 || m == null) "
                        "{ return 1; }\n    while (a-- > 0) { a = a > 3 ? 1 : 2; }\n    try { g(); } catch "
                        "(RuntimeException e) { }\n    return 0;\n  }\n  <T extends Comparable<? super T>> void g() {\n"
                        "    Runnable r = () -> { if (true) { } };\n  }\n}\n", "java").code
        got = {f.name: f.complexity for f in functions.functions(code, "java")}
        # f: if, ||, while, ?:, catch = 5 -> 6; g: 1; the lambda: if -> 2
        self.assertEqual(got, {"f": 6, "g": 1, "<lambda>": 2})


class Duplication(unittest.TestCase):
    def test_shared_windows_with_the_vendor_name_replaced(self):
        block = "\n".join(f"    value_{k} = acme_call({k})" for k in range(8))
        a = make_repo(("python",), {"python": "def f():\n" + block + "\n"}, vendor="acme")
        b = make_repo(("python",), {"python": "def f():\n" + block.replace("acme", "zeta") + "\n    unique = 1\n"},
                      vendor="zeta")
        shutil.copytree(b / "vdbc-python/drivers/zeta", a / "vdbc-python/drivers/zeta")
        measured = {m.driver: m for m in metrics.measure(model.discover(a))}
        self.assertEqual(measured["python/acme"].duplicated_lines, 9)  # def f() and the 8 lines
        self.assertEqual(measured["python/zeta"].duplicated_lines, 9)
        self.assertEqual(measured["python/zeta"].normalized_lines, 10)


class CoreIdentity(unittest.TestCase):
    def _core(self, host: str, text: str) -> Path:
        root = make_repo(("python",))
        where = {"python": "vdbc-python/core/src/vecdsl/x.py", "typescript": "vdbc-typescript/core/src/x.ts",
                 "java": "vdbc-java/core/src/main/java/org/ftn/vecdsl/vdbc/core/X.java"}[host]
        path = root / where
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
        return root

    def test_vendor_branch_and_literal_found_comment_ignored(self):
        root = self._core("typescript", '// qdrant is mentioned in a comment\nif (vendor === "qdrant") { x(); }\n'
                                        'const sdk = "@qdrant/js-client-rest";\n')
        got = [(o.kind, o.vendor) for o in core_identity.scan(root)]
        self.assertIn(("branch", "*"), got)
        self.assertIn(("string", "qdrant"), got)
        self.assertEqual(sum(1 for o in core_identity.scan(root) if o.line == 1), 0)

    def test_python_docstring_ignored_code_found(self):
        root = self._core("python", '"""Mentions duckdb."""\nif target == "duckdb":\n    pass\n')
        got = [(o.line, o.kind, o.vendor) for o in core_identity.scan(root)]
        self.assertEqual(got, [(2, "branch", "*"), (2, "string", "duckdb")])

    def test_register(self):
        root = self._core("java", 'class X { boolean f(String vendor) { return vendor.equals("milvus"); } }\n')
        found = core_identity.scan(root)
        stale = core_identity.apply_register(found, [{"host": "java", "file": "X\\.java$", "line": "equals",
                                                      "reason": "r"}])
        self.assertEqual(stale, [])
        self.assertTrue(all(o.reason == "r" for o in found))


class Register(unittest.TestCase):
    def test_allowed_and_stale(self):
        f = [rules.Finding("ARCH-LOG", "python/a", "x", 1, "call print", "m")]
        register = [{"rule": "ARCH-LOG", "drivers": ["python/a", "python/b"], "symbol": "call print", "reason": "r"},
                    {"rule": "ARCH-SLEEP", "drivers": ["python/a"], "symbol": ".*", "reason": "r"}]
        stale = rules.apply_register(f, register, {"python/a", "python/b"})
        self.assertEqual(f[0].allowed, "r")
        self.assertEqual([s["stale"] for s in stale], ["no finding for python/b", "no finding uses the entry"])
        # an unplaced driver that is not present is not stale
        f = [rules.Finding("ARCH-LOG", "python/a", "x", 1, "call print", "m")]
        self.assertEqual(rules.apply_register(f, register[:1], {"python/a"}), [])


class Command(unittest.TestCase):
    def _run(self, *argv: str) -> tuple[int, str]:
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = check.main(list(argv))
        return code, out.getvalue()

    def _repo_with_budget(self) -> Path:
        root = make_repo()
        empty = root / "empty.json"
        empty.write_text('{"exceptions": [], "justified": []}')
        code, text = self._run("--repo", str(root), "--write-baseline", "--register", str(empty), "--core-register",
                               str(empty), "--budget", str(root / "none.json"))
        self.assertEqual(code, 0)
        (root / "budget.json").write_text(text)
        return root

    def test_pass_then_fail_on_a_violation_and_on_growth(self):
        root = self._repo_with_budget()
        args = ["--repo", str(root), "--register", str(root / "empty.json"), "--core-register", str(root / "empty.json"),
                "--budget", str(root / "budget.json")]
        code, text = self._run(*args)
        self.assertEqual(code, 0, text)
        self.assertIn("architecture: PASS", text)
        source = root / "vdbc-python/drivers/acme/src/vecdsl_driver_acme/__init__.py"
        clean = source.read_text()
        source.write_text(clean.replace("        return None\n", "        print(session)\n        return None\n", 1))
        code, text = self._run(*args)
        self.assertEqual(code, 1)
        self.assertIn("VIOLATION ARCH-LOG", text)
        source.write_text(clean + "\n" + "\n".join(f"_X{k} = {k}" for k in range(60)) + "\n")
        code, text = self._run(*args)
        self.assertEqual(code, 1)
        self.assertIn("OVER BUDGET python/acme", text)

    def test_a_new_driver_gets_the_host_ceiling(self):
        root = self._repo_with_budget()
        budget = json.loads((root / "budget.json").read_text())
        budget["drivers"].pop("python/acme")
        budget["hosts"]["python"]["new_driver_hand_lines"] = 10
        (root / "budget.json").write_text(json.dumps(budget))
        code, text = self._run("--repo", str(root), "--register", str(root / "empty.json"), "--core-register",
                               str(root / "empty.json"), "--budget", str(root / "budget.json"))
        self.assertEqual(code, 1)
        self.assertIn("OVER BUDGET python/acme: hand-written lines", text)

    def test_missing_budget_fails(self):
        root = make_repo()
        code, text = self._run("--repo", str(root), "--budget", str(root / "none.json"))
        self.assertEqual(code, 1)
        self.assertIn("NO BUDGET", text)

    def test_not_a_repository(self):
        self.assertEqual(self._run("--repo", str(TOOL))[0], 2)


@unittest.skipUnless((REPO / "vdbc" / "SPEC.md").is_file() and (REPO / "vdbc-python" / "drivers").is_dir(),
                     "not inside the repository")
class Repository(unittest.TestCase):
    def test_the_repository_passes(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = check.main(["--repo", str(REPO)])
        self.assertEqual(code, 0, out.getvalue())


if __name__ == "__main__":
    unittest.main()
