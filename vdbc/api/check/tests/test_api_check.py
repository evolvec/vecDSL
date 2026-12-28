"""Tests of api_check.py (D36): every contract is proven on a synthetic breaking change (the check fails)
and a synthetic additive change (the check passes), on copies of the repository's own sources, so a test fails when a
dumper stops seeing what it should. Run: python -m unittest discover -s vdbc/api/check/tests -v

Contracts whose tool is missing here (node with typescript, javac, a vecdsl-cli jar) are skipped with the reason;
CI installs every tool, so nothing is skipped there (api.yml runs with VDBC_API_TESTS_STRICT=1).
"""
from __future__ import annotations

import contextlib
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))

import api_check  # noqa: E402

REPO = HERE.parent.parent.parent.parent
STRICT = os.environ.get("VDBC_API_TESTS_STRICT") == "1"
COPY_IGNORE = shutil.ignore_patterns("node_modules", "target", "build", "dist", "work", "_stage", "__pycache__",
                                     ".venv*", ".mypy_cache")
BASE_PATHS = ["vdbc/api", "vdbc/SPEC.md", "spec/ir", "vecdsl-cli/PROTOCOL.md", "vecdsl-cli/pom.xml",
              "vdbc-tck/ADAPTER.md", "vdbc-tck/run_tck.py", "org.ftn.vecDSL/src/org/ftn/vecDSL/coverage/index",
              "vecdsl-mcp/src/vecdsl_mcp",
              "vscode-vecdsl/package.json"]


def run(*argv: str) -> tuple[int, str]:
    out = io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
        code = api_check.main(list(argv))
    return code, out.getvalue()


def tool_missing(contract: str) -> str | None:
    try:
        api_check.run_dump(api_check.BY_ID[contract], REPO)
    except api_check.Skip as skip:
        return str(skip)
    return None


class Tree:
    """Two copies of the contract sources in folders whose names contain a space: base and head."""

    def __init__(self, paths: list[str]) -> None:
        self.tmp = tempfile.TemporaryDirectory(prefix="api check ")
        self.base = Path(self.tmp.name) / "base tree"
        self.head = Path(self.tmp.name) / "head tree"
        for root in (self.base, self.head):
            for rel in paths:
                source = REPO / rel
                target = root / rel
                if source.is_dir():
                    shutil.copytree(source, target, ignore=COPY_IGNORE)
                elif source.is_file():
                    target.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(source, target)

    def edit(self, rel: str, old: str, new: str, count: int = 1) -> None:
        path = self.head / rel
        text = path.read_text(encoding="utf-8")
        if old not in text:
            raise AssertionError(f"{rel}: the text to replace was not found: {old[:80]!r}")
        path.write_text(text.replace(old, new, count), encoding="utf-8", newline="\n")

    def write(self, rel: str, text: str) -> None:
        path = self.head / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8", newline="\n")

    def check(self, contract: str, update: bool = True) -> tuple[int, str]:
        """The pull request flow: the baseline is updated in the head, then the head is checked against the base."""
        if update:
            code, out = run("--root", str(self.head), "update", "--contract", contract)
            assert code == 0, out
        return run("--root", str(self.head), "check", "--contract", contract, "--base-root", str(self.base))

    def close(self) -> None:
        self.tmp.cleanup()


class ContractCase(unittest.TestCase):
    contract = ""
    paths = BASE_PATHS

    def setUp(self) -> None:
        reason = tool_missing(self.contract) if self.contract else None
        if reason:
            if STRICT:
                self.fail(f"{self.contract}: {reason}")
            self.skipTest(reason)
        self.tree = Tree(self.paths)

    def tearDown(self) -> None:
        if hasattr(self, "tree"):
            self.tree.close()

    def assertBreaking(self, result: tuple[int, str], key_part: str) -> None:
        code, out = result
        self.assertEqual(code, 1, out)
        self.assertRegex(out, rf"breaking\s+\w+\s+{re.escape(self.contract)} [^\n]*{re.escape(key_part)}")
        self.assertIn("unannounced breaking change", out)

    def assertAdditive(self, result: tuple[int, str], key_part: str) -> None:
        code, out = result
        self.assertEqual(code, 0, out)
        self.assertRegex(out, rf"additive\s+\w+\s+{re.escape(self.contract)} [^\n]*{re.escape(key_part)}")
        self.assertNotIn("FAIL", out)


class Unchanged(ContractCase):
    def test_every_contract_unchanged_passes(self) -> None:
        code, out = run("--root", str(self.tree.head), "check", "--base-root", str(self.tree.base),
                        "--skip-freshness")
        self.assertEqual(code, 0, out)
        self.assertNotIn(" breaking ", out.replace("0 breaking", ""))

    def test_committed_baselines_are_fresh(self) -> None:
        code, out = run("--root", str(REPO), "check")
        self.assertEqual(code, 0, out)

    def test_stale_baseline_fails(self) -> None:
        self.tree.edit("vdbc/api/python/vecdsl/vdbc.pyi", "def driver(vendor: str) -> Driver: ...",
                       "def driver(vendor: str) -> Driver: ...\n\ndef extra() -> None: ...")
        code, out = run("--root", str(self.tree.head), "check", "--contract", "api.python")
        self.assertEqual(code, 1, out)
        self.assertIn("is stale", out)


class PythonApi(ContractCase):
    contract = "api.python"

    def test_breaking_required_parameter(self) -> None:
        self.tree.edit("vdbc/api/python/vecdsl/vdbc.pyi", "def driver(vendor: str) -> Driver: ...",
                       "def driver(vendor: str, host: str) -> Driver: ...")
        self.assertBreaking(self.tree.check(self.contract), "vdbc.driver")

    def test_breaking_removed_class(self) -> None:
        self.tree.edit("vdbc/api/python/vecdsl/vdbc.pyi", "class ColumnInfo:", "class _ColumnInfo:")
        self.assertBreaking(self.tree.check(self.contract), "vdbc.ColumnInfo")

    def test_additive_optional_parameter(self) -> None:
        self.tree.edit("vdbc/api/python/vecdsl/vdbc.pyi", "def driver(vendor: str) -> Driver: ...",
                       "def driver(vendor: str, host: str | None = None) -> Driver: ...")
        self.assertAdditive(self.tree.check(self.contract), "vdbc.driver")

    def test_additive_enum_member(self) -> None:
        self.tree.edit("vdbc/api/python/vecdsl/vdbc.pyi", "class OnError(enum.Enum):",
                       "class OnError(enum.Enum):\n    RETRY = \"retry\"")
        self.assertAdditive(self.tree.check(self.contract), "vdbc.OnError")


class PythonSpi(ContractCase):
    contract = "spi.python"

    def test_breaking_member_drivers_implement(self) -> None:
        self.tree.edit("vdbc/api/python/vecdsl/spi.pyi", "    def accepts(self, url: str) -> bool: ...",
                       "    def accepts(self, url: str) -> bool: ...\n    def ping(self) -> None: ...")
        self.assertBreaking(self.tree.check(self.contract), "spi.VendorDriver.ping")

    def test_additive_member_core_provides(self) -> None:
        self.tree.edit("vdbc/api/python/vecdsl/spi.pyi", "    native_score: bool\n",
                       "    native_score: bool\n    deadline_ms: int | None\n")
        self.assertAdditive(self.tree.check(self.contract), "spi.ExecutionContext.deadline_ms")


class TypeScriptApi(ContractCase):
    contract = "api.typescript"

    def test_breaking_removed_member(self) -> None:
        self.tree.edit("vdbc/api/typescript/vdbc.d.ts", "export declare function drivers(): readonly Driver[];\n", "")
        self.assertBreaking(self.tree.check(self.contract), "drivers")

    def test_breaking_required_listener_member(self) -> None:
        text = (self.tree.head / "vdbc/api/typescript/vdbc.d.ts").read_text(encoding="utf-8")
        start = text.index("export interface Listener {")
        self.tree.edit("vdbc/api/typescript/vdbc.d.ts", text[start:start + len("export interface Listener {")],
                       "export interface Listener {\n  flush(): void;")
        self.assertBreaking(self.tree.check(self.contract), "Listener.flush")

    def test_additive_optional_option(self) -> None:
        self.tree.edit("vdbc/api/typescript/vdbc.d.ts", "export interface ConnectOptions {",
                       "export interface ConnectOptions {\n  readonly label?: string;")
        self.assertAdditive(self.tree.check(self.contract), "ConnectOptions.label")

    def test_additive_literal(self) -> None:
        self.tree.edit("vdbc/api/typescript/vdbc.d.ts", 'export type OnError = "stop" | "continue";',
                       'export type OnError = "stop" | "continue" | "retry";')
        self.assertAdditive(self.tree.check(self.contract), "OnError")


class TypeScriptSpi(ContractCase):
    contract = "spi.typescript"

    def test_breaking_required_driver_method(self) -> None:
        self.tree.edit("vdbc/api/typescript/vdbc.d.ts", "  accepts(url: string): boolean;\n  open(",
                       "  accepts(url: string): boolean;\n  ping(): Promise<void>;\n  open(")
        self.assertBreaking(self.tree.check(self.contract), "VendorDriver.ping")

    def test_breaking_narrowed_failure_code(self) -> None:
        self.tree.edit("vdbc/api/typescript/vdbc.d.ts", '"VE000" | "VE001" | "VE002" | "VE003" | "VN000"',
                       '"VE000" | "VE001" | "VE002" | "VN000"')
        self.assertBreaking(self.tree.check(self.contract), "VendorFailure.code")

    def test_additive_optional_driver_method(self) -> None:
        self.tree.edit("vdbc/api/typescript/vdbc.d.ts", "  accepts(url: string): boolean;\n  open(",
                       "  accepts(url: string): boolean;\n  ping?(): Promise<void>;\n  open(")
        self.assertAdditive(self.tree.check(self.contract), "VendorDriver.ping")


class JavaApi(ContractCase):
    contract = "api.java"
    paths = BASE_PATHS

    def test_breaking_removed_method(self) -> None:
        path = "vdbc/api/java/org/ftn/vecdsl/vdbc/ResultSet.java"
        text = (self.tree.head / path).read_text(encoding="utf-8")
        match = re.search(r"\n\t(?:/\*\*(?:[^*]|\*(?!/))*\*/\n\t)?[^\n]*\bnext\(\);\n", text)
        self.assertIsNotNone(match, "ResultSet.next() not found")
        self.tree.write(path, text.replace(match.group(0), "\n"))
        self.assertBreaking(self.tree.check(self.contract), "ResultSet#next()")

    def test_additive_default_method(self) -> None:
        path = "vdbc/api/java/org/ftn/vecdsl/vdbc/Listener.java"
        text = (self.tree.head / path).read_text(encoding="utf-8")
        index = text.rindex("}")
        self.tree.write(path, text[:index] + "\tdefault void flush() {\n\t}\n" + text[index:])
        self.assertAdditive(self.tree.check(self.contract), "Listener#flush()")


class JavaSpi(ContractCase):
    contract = "spi.java"

    def test_breaking_abstract_driver_method(self) -> None:
        path = "vdbc/api/java/org/ftn/vecdsl/vdbc/spi/VendorDriver.java"
        text = (self.tree.head / path).read_text(encoding="utf-8")
        index = text.rindex("}")
        self.tree.write(path, text[:index] + "\tvoid ping();\n" + text[index:])
        self.assertBreaking(self.tree.check(self.contract), "spi.VendorDriver#ping()")

    def test_additive_default_driver_method(self) -> None:
        path = "vdbc/api/java/org/ftn/vecdsl/vdbc/spi/VendorDriver.java"
        text = (self.tree.head / path).read_text(encoding="utf-8")
        index = text.rindex("}")
        self.tree.write(path, text[:index] + "\tdefault void ping() {\n\t}\n" + text[index:])
        self.assertAdditive(self.tree.check(self.contract), "spi.VendorDriver#ping()")


class IrSchema(ContractCase):
    contract = "ir.schema"

    def _schema(self, version: str) -> tuple[str, dict]:
        rel = f"spec/ir/vecdsl-ir-{version}.schema.json"
        return rel, json.loads((self.tree.head / rel).read_text(encoding="utf-8"))

    def _save(self, rel: str, schema: dict) -> None:
        self.tree.write(rel, json.dumps(schema, indent=2) + "\n")

    def test_breaking_required_property_in_a_released_version(self) -> None:
        rel, schema = self._schema("1.1")
        document = schema["$defs"]["document"]
        document.setdefault("required", []).append("extraRequired")
        self._save(rel, schema)
        self.assertBreaking(self.tree.check(self.contract, update=False), "document")

    def test_breaking_new_minor_version_that_narrows(self) -> None:
        rel, schema = self._schema("1.1")
        schema["$defs"]["VendorId"]["enum"].remove("duckdb")
        self._save("spec/ir/vecdsl-ir-1.2.schema.json", schema)
        self.assertBreaking(self.tree.check(self.contract, update=False), "VendorId")

    def test_additive_new_minor_version_that_widens(self) -> None:
        rel, schema = self._schema("1.1")
        schema["$defs"]["VendorId"]["enum"].append("turbopuffer")
        self._save("spec/ir/vecdsl-ir-1.2.schema.json", schema)
        self.assertAdditive(self.tree.check(self.contract, update=False), "VendorId")

    def test_breaking_new_constraint_in_a_new_minor_version(self) -> None:
        rel, schema = self._schema("1.1")
        schema["$defs"]["document"]["propertyNames"] = {"pattern": "^[a-z-]+$"}
        self._save("spec/ir/vecdsl-ir-1.2.schema.json", schema)
        self.assertBreaking(self.tree.check(self.contract, update=False), "document/propertyNames")

    def test_additive_new_definition(self) -> None:
        rel, schema = self._schema("1.1")
        schema["$defs"]["Hint"] = {"type": "object", "properties": {"text": {"type": "string"}}}
        self._save("spec/ir/vecdsl-ir-1.2.schema.json", schema)
        code, out = self.tree.check(self.contract, update=False)
        self.assertEqual(code, 0, out)
        self.assertIn("1.2:/$defs/Hint", out)
        self.assertNotIn("1.2:/$defs/Hint/properties", out)

    def test_real_history_1_0_to_1_1_is_additive(self) -> None:
        (self.tree.base / "spec/ir/vecdsl-ir-1.1.schema.json").unlink()
        code, out = self.tree.check(self.contract, update=False)
        self.assertEqual(code, 0, out)
        self.assertIn("new minor schema version, widens 1.0", out)


class ServeProtocol(ContractCase):
    contract = "protocol.serve"

    def test_breaking_removed_result_field(self) -> None:
        self.tree.edit("vecdsl-cli/PROTOCOL.md", "| `hosts` | string[] |", "| `hostsList` | string[] |")
        self.assertBreaking(self.tree.check(self.contract), "initialize.field:hosts")

    def test_breaking_required_parameter(self) -> None:
        self.tree.edit("vecdsl-cli/PROTOCOL.md", "| `generate` | boolean, optional |",
                       "| `generate` | boolean, optional |\n| `deadline` | number | the deadline in ms |")
        self.assertBreaking(self.tree.check(self.contract), "prepare.parameter:deadline")

    def test_additive_optional_parameter_and_field(self) -> None:
        self.tree.edit("vecdsl-cli/PROTOCOL.md", "| `generate` | boolean, optional |",
                       "| `deadline` | number, optional | the deadline in ms |\n| `generate` | boolean, optional |")
        self.assertAdditive(self.tree.check(self.contract), "prepare.parameter:deadline")


class AdapterProtocol(ContractCase):
    contract = "protocol.tck-adapter"

    def test_breaking_new_step_every_adapter_must_handle(self) -> None:
        self.tree.edit("vdbc-tck/ADAPTER.md", "| `check` | |", "| `check` | |\n| `ping` | | answer at once |")
        self.assertBreaking(self.tree.check(self.contract), "step:ping")

    def test_additive_field_the_runner_sends(self) -> None:
        self.tree.edit("vdbc-tck/ADAPTER.md", "`type`, `kit` (`vdbc-tck/0.1`),",
                       "`type`, `seed`, `kit` (`vdbc-tck/0.1`),")
        self.assertAdditive(self.tree.check(self.contract), "hello(to adapter).seed")


class Errors(ContractCase):
    contract = "errors"

    def test_breaking_transient_flag(self) -> None:
        self.tree.edit("vdbc/SPEC.md", "| VN001 | connection | connection lost | yes |",
                       "| VN001 | connection | connection lost | no |")
        self.assertBreaking(self.tree.check(self.contract), "code:VN001")

    def test_additive_new_code(self) -> None:
        self.tree.edit("vdbc/SPEC.md", "| VN004 | connection | client object of the wrong type for the target | no |",
                       "| VN004 | connection | client object of the wrong type for the target | no |\n"
                       "| VN005 | connection | driver incompatible with the core | no |")
        self.assertAdditive(self.tree.check(self.contract), "code:VN005")


class CoverageIndex(ContractCase):
    contract = "coverage-index"

    def _rewrite(self, change) -> None:
        folder = self.tree.head / "org.ftn.vecDSL/src/org/ftn/vecDSL/coverage/index"
        for path in folder.glob("*.json"):
            data = json.loads(path.read_text(encoding="utf-8"))
            change(data)
            path.write_text(json.dumps(data), encoding="utf-8")

    def test_breaking_removed_row_field(self) -> None:
        self._rewrite(lambda d: [c.pop("calls") for c in d["constructs"]])
        self.assertBreaking(self.tree.check(self.contract), "row.calls")

    def test_additive_new_row_field(self) -> None:
        self._rewrite(lambda d: [c.setdefault("since", "1.1") for c in d["constructs"]])
        self.assertAdditive(self.tree.check(self.contract), "row.since")


class Editor(ContractCase):
    contract = "editor"

    def test_breaking_removed_setting(self) -> None:
        self.tree.edit("vscode-vecdsl/package.json", '"vecdsl.lsp.log"', '"vecdsl.lsp.logFile"')
        self.assertBreaking(self.tree.check(self.contract), "setting:vecdsl.lsp.log")


class Mcp(ContractCase):
    contract = "mcp"

    def test_breaking_required_argument(self) -> None:
        self.tree.edit("vecdsl-mcp/src/vecdsl_mcp/server.py", "def vecdsl_validate(program: Program,",
                       "def vecdsl_validate(program: Program, strict: bool,")
        self.assertBreaking(self.tree.check(self.contract), "tool:vecdsl_validate.strict")


class Env(ContractCase):
    contract = "env"
    paths = BASE_PATHS + ["vdbc-python/core/src"]

    def test_breaking_removed_variable(self) -> None:
        path = self.tree.head / "vdbc-python/core/src/vecdsl/vdbc.py"
        text = path.read_text(encoding="utf-8")
        self.assertIn('"VECDSL_EVENTS"', text)
        path.write_text(text.replace('"VECDSL_EVENTS"', '"VECDSL_EVENT_FILE"'), encoding="utf-8")
        result = run("--root", str(self.tree.head), "diff", "--contract", "env", "--base-root", str(self.tree.base))
        self.assertRegex(result[1], r"breaking\s+removed\s+env env:VECDSL_EVENTS")
        self.assertRegex(result[1], r"additive\s+added\s+env env:VECDSL_EVENT_FILE")


class Cli(unittest.TestCase):
    USAGE = ("usage:\n  vecdsl check <files or folders> [--no-coverage] [--json [-o <folder>]]\n"
             "  vecdsl serve\nevery command accepts --verbose; exit status: 0 ok, 1 diagnostics or differences, "
             "2 usage error, 3 internal error\n")

    def test_removed_flag_is_breaking_added_command_additive(self) -> None:
        old = api_check.parse_cli_usage(self.USAGE)
        new = api_check.parse_cli_usage(self.USAGE.replace(" [--no-coverage]", "").replace(
            "  vecdsl serve\n", "  vecdsl serve\n  vecdsl lint <file>\n"))
        changes = {c.key: c.verdict for c in api_check.compare("cli", old, new)}
        self.assertEqual(changes, {"command:check.--no-coverage": "breaking", "command:lint": "additive"})


class Drift(unittest.TestCase):
    """The documents the protocol baselines are read from match what the programs do."""

    def setUp(self) -> None:
        self.tree = Tree(["vdbc-tck/ADAPTER.md", "vdbc-tck/run_tck.py", "vecdsl-cli/PROTOCOL.md"])

    def tearDown(self) -> None:
        self.tree.close()

    def test_adapter_document_and_runner_agree(self) -> None:
        self.assertEqual(api_check.adapter_hello_problems(REPO, api_check.dump_adapter(REPO)), [])

    def test_adapter_field_missing_from_the_document_is_found(self) -> None:
        self.tree.edit("vdbc-tck/ADAPTER.md", "`protocol` (1), `vdbc` (`0.1`),", "`protocol` (1),")
        problems = api_check.adapter_hello_problems(self.tree.head, api_check.dump_adapter(self.tree.head))
        self.assertEqual(problems, ["adapter hello: run_tck.py sends 'vdbc', ADAPTER.md does not list it"])

    def test_serve_process_and_document_agree(self) -> None:
        jar = api_check.cli_jar(REPO, None)
        if jar is None:
            if STRICT:
                self.fail("no vecdsl-cli jar (VECDSL_CLI_JAR)")
            self.skipTest("no vecdsl-cli jar (VECDSL_CLI_JAR)")
        answers = api_check.serve_exchange(jar, [
            {"jsonrpc": "2.0", "id": 1, "method": "initialize"},
            {"jsonrpc": "2.0", "id": 2, "method": "prepare", "params": {
                "text": api_check.LIVE_PROGRAM, "target": "lancedb", "host": "python", "generate": True}},
            {"jsonrpc": "2.0", "id": 3, "method": "shutdown"}])
        self.assertEqual(api_check.live_serve_problems(api_check.dump_serve(REPO), answers), [])
        self.tree.edit("vecdsl-cli/PROTOCOL.md", "| `build` | string |", "| `buildId` | string |")
        problems = api_check.live_serve_problems(api_check.dump_serve(self.tree.head), answers)
        self.assertIn("serve initialize: the process sends 'build', PROTOCOL.md does not document it", problems)
        self.assertIn("serve initialize: PROTOCOL.md documents 'buildId', the process does not send it", problems)


class Announcements(ContractCase):
    contract = "api.python"

    def _break(self) -> None:
        self.tree.edit("vdbc/api/python/vecdsl/vdbc.pyi", "def driver(vendor: str) -> Driver: ...",
                       "def driver(vendor: str, host: str) -> Driver: ...")

    def _announce(self, version: str, pattern: str = "vdbc.driver") -> None:
        self.tree.write("vdbc/api/baseline/announced.json", json.dumps({"announcements": [
            {"contract": "api.python", "elements": [pattern], "version": version, "ref": "D99 (test)"}]}))

    def _release(self, version: str) -> None:
        path = self.tree.head / "vdbc/api/baseline/released.json"
        data = json.loads(path.read_text(encoding="utf-8"))
        data["released"]["api.python"] = version
        path.write_text(json.dumps(data), encoding="utf-8")

    def test_announced_breaking_change_passes(self) -> None:
        self._break()
        self._announce("0.1")
        code, out = self.tree.check(self.contract)
        self.assertEqual(code, 0, out)
        self.assertIn("(announced: 0.1, D99 (test))", out)

    def test_announcement_for_another_version_does_not_cover(self) -> None:
        self._break()
        self._announce("0.2")
        self.assertEqual(self.tree.check(self.contract)[0], 1)

    def test_after_release_a_breaking_change_needs_the_next_minor(self) -> None:
        self._break()
        self._release("0.1")
        self._announce("0.1")
        code, out = self.tree.check(self.contract)
        self.assertEqual(code, 1, out)
        self.assertIn("needs a version above it", out)
        self.tree.edit("vdbc/api/python/vecdsl/vdbc.pyi", 'apilevel: Literal["vdbc-0.1"]',
                       'apilevel: Literal["vdbc-0.2"]')
        self._announce("0.2")
        code, out = self.tree.check(self.contract)
        self.assertEqual(code, 0, out)


class Matrix(unittest.TestCase):
    PATHS = ["vdbc/SPEC.md", "vdbc/api", "vdbc/COMPATIBILITY.md", "vdbc-python/core/pyproject.toml",
             "vdbc-python/core/src/vecdsl", "vdbc-typescript/core/package.json", "vdbc-typescript/core/src",
             "vdbc-java/core/pom.xml", "vdbc-java/core/src/main", "vecdsl-cli/PROTOCOL.md", "vecdsl-cli/pom.xml",
             "vdbc-tck/ADAPTER.md", "vdbc-tck/run_tck.py", "spec/ir", "vecdsl-mcp/src/vecdsl_mcp/__init__.py",
             "vscode-vecdsl/package.json", "vdbc-python/drivers", "vdbc-typescript/drivers", "vdbc-java/drivers"]

    def setUp(self) -> None:
        self.tree = Tree(self.PATHS)

    def tearDown(self) -> None:
        self.tree.close()

    def test_missing_entry_point_fails(self) -> None:
        self.tree.edit("vdbc-python/drivers/qdrant/pyproject.toml", '[project.entry-points."vecdsl.drivers"]',
                       '[project.entry-points."vecdsl.plugins"]')
        code, out = run("--root", str(self.tree.head), "matrix")
        self.assertEqual(code, 1, out)
        self.assertIn("qdrant (python): no entry point qdrant in the group vecdsl.drivers", out)

    def test_tree_passes(self) -> None:
        code, out = run("--root", str(self.tree.head), "matrix")
        self.assertEqual(code, 0, out)

    def test_driver_range_that_excludes_the_core_fails(self) -> None:
        self.tree.edit("vdbc-python/drivers/qdrant/pyproject.toml", '"vecdsl>=0.2.0,<0.3"', '"vecdsl>=0.3.0,<0.4"')
        code, out = run("--root", str(self.tree.head), "matrix")
        self.assertEqual(code, 1, out)
        self.assertIn("qdrant (python): core 0.2.0 outside its range >=0.3.0,<0.4", out)

    def test_stale_matrix_document_fails(self) -> None:
        self.tree.edit("vdbc-typescript/drivers/redis/package.json", '"version": "0.1.0"', '"version": "0.1.1"')
        code, out = run("--root", str(self.tree.head), "matrix")
        self.assertEqual(code, 1, out)
        self.assertIn("the matrix is stale", out)
        code, out = run("--root", str(self.tree.head), "matrix", "--write")
        self.assertEqual(code, 0, out)
        self.assertIn("| redis | typescript | 0.1.1 |", (self.tree.head / "vdbc/COMPATIBILITY.md").read_text("utf-8"))

    def test_sdk_range_that_differs_from_the_package_pin_fails(self) -> None:
        self.tree.edit("vdbc-python/drivers/qdrant/src/vecdsl_driver_qdrant/__init__.py",
                       'SUPPORTED = "qdrant-client>=1.20.0,<1.21"', 'SUPPORTED = "qdrant-client>=1.19.0,<1.21"')
        code, out = run("--root", str(self.tree.head), "matrix")
        self.assertEqual(code, 1, out)
        self.assertIn("qdrant (python): SUPPORTED", out)

    def test_markers_that_disagree_fail(self) -> None:
        self.tree.edit("vdbc/api/typescript/vdbc.d.ts", 'VDBC_VERSION: "0.1"', 'VDBC_VERSION: "0.2"')
        code, out = run("--root", str(self.tree.head), "matrix")
        self.assertEqual(code, 1, out)
        self.assertIn("VDBC version markers differ", out)

    def test_a_java_core_range_is_not_soft_and_strict_passes(self) -> None:  # D40
        code, out = run("--root", str(self.tree.head), "--strict", "matrix")
        self.assertEqual(code, 0, out)
        self.assertNotIn("soft core requirement", out)
        text = (self.tree.head / "vdbc/COMPATIBILITY.md").read_text("utf-8")
        self.assertIn("| duckdb | java | 0.1.0 | [0.1.0,0.2.0) |", text)
        self.assertIn("| duckdb | python | 0.1.0 | >=0.2.0,<0.3 | 0.1 | >=1.0,<2.0 |", text)

    def test_a_bare_java_core_version_fails_strict(self) -> None:  # D40
        self.tree.edit("vdbc-java/drivers/duckdb/pom.xml", "<version>[0.1.0,0.2.0)</version>", "<version>0.1.0</version>")
        code, out = run("--root", str(self.tree.head), "--strict", "matrix")
        self.assertEqual(code, 1, out)
        self.assertIn("soft core requirement", out)

    def test_ranges(self) -> None:
        self.assertTrue(api_check._in_range("0.2.0", ">=0.2.0,<0.3"))
        self.assertFalse(api_check._in_range("0.3.0", ">=0.2.0,<0.3"))
        self.assertTrue(api_check._in_range("0.1.0", ">=0.1.0 <0.2.0"))
        self.assertTrue(api_check._in_range("0.1.5", "[0.1.0,0.2.0)"))
        self.assertFalse(api_check._in_range("0.2.0", "[0.1.0,0.2.0)"))
        self.assertIsNone(api_check._in_range("0.1.0", "0.1.0"))


@unittest.skipIf(shutil.which("git") is None, "git not found")
class BaseRevision(unittest.TestCase):
    """check --base-rev reads the base with git archive: a commit that breaks the API fails, the next that only adds
    passes. This is the path CI takes on a pull request."""

    def test_base_rev(self) -> None:
        tree = Tree(["vdbc/api", "vdbc/SPEC.md"])
        try:
            repo = tree.head
            env = dict(os.environ, GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@t", GIT_COMMITTER_NAME="t",
                       GIT_COMMITTER_EMAIL="t@t")

            def git(*args: str) -> None:
                subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True, env=env)

            git("init", "-q")
            git("add", "-A")
            git("commit", "-qm", "base")
            stub = repo / "vdbc/api/python/vecdsl/vdbc.pyi"
            stub.write_text(stub.read_text(encoding="utf-8").replace(
                "def driver(vendor: str) -> Driver: ...", "def driver(vendor: str, host: str) -> Driver: ..."),
                encoding="utf-8", newline="\n")
            run("--root", str(repo), "update", "--contract", "api.python")
            git("commit", "-qam", "break")
            code, out = run("--root", str(repo), "check", "--contract", "api.python", "--base-rev", "HEAD~1")
            self.assertEqual(code, 1, out)
            code, out = run("--root", str(repo), "announce", "--contract", "api.python", "--rev", "HEAD",
                            "--ref", "D99 (test)")
            self.assertIn("api.python: 1 breaking change(s) announced as D99 (test)", out)
            code, out = run("--root", str(repo), "check", "--contract", "api.python", "--base-rev", "HEAD~1")
            self.assertEqual(code, 0, out)
            git("commit", "-qam", "announce")
            stub.write_text(stub.read_text(encoding="utf-8").replace(
                "def driver(vendor: str, host: str) -> Driver: ...",
                "def driver(vendor: str, host: str, port: int | None = None) -> Driver: ..."),
                encoding="utf-8", newline="\n")
            run("--root", str(repo), "update", "--contract", "api.python")
            git("commit", "-qam", "add")
            code, out = run("--root", str(repo), "check", "--contract", "api.python", "--base-rev", "HEAD~1")
            self.assertEqual(code, 0, out)
            self.assertIn("additive", out)
        finally:
            tree.close()


if __name__ == "__main__":
    unittest.main()
