"""Every tool, resource and prompt through a real stdio session (official MCP client, server in a child process)."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

import pytest

from _client import ROOT, connect, demo, run, structured
from vecdsl_mcp import engine
from vecdsl_mcp.server import SPEC_RESOURCES, sample_names

TOOLS = ["vecdsl_validate", "vecdsl_explain", "vecdsl_capabilities", "vecdsl_generate", "vecdsl_execute"]
FUZZY = '\ntypos: search in products top 3 query text "databse" fields [title] fuzziness "1" output [title]\n'
MANHATTAN = ("\ncreateSignals: create collection signals { primary id field id type int vector-field embedding type "
             "float_vector dim 4 metric manhattan } if-not-exists\n")
SEED_ONLY = demo().split("\nsimilar:")[0] + "\n"
EXPECTED_SIMILAR = [(1, 1.0), (2, 0.977841), (4, 0.754831)]


def similar_of(content: dict[str, Any]) -> list[tuple[Any, float]]:
    statement = next(s for s in content["statements"] if s["label"] == "similar")
    return [(h["key"], round(h["score"], 6)) for h in statement["rows"]]


def test_listing_and_schemas() -> None:
    async def scenario() -> None:
        async with connect() as client:
            tools = (await client.list_tools()).tools
            assert [t.name for t in tools] == TOOLS
            for tool in tools:
                assert tool.output_schema is not None and tool.output_schema.get("type") == "object", tool.name
                assert tool.description and tool.input_schema["type"] == "object"
                assert tool.annotations is not None
            by_name = {t.name: t for t in tools}
            assert by_name["vecdsl_validate"].annotations.read_only_hint is True
            assert by_name["vecdsl_execute"].annotations.read_only_hint is True  # started without --allow-write
            assert by_name["vecdsl_execute"].annotations.destructive_hint is False
            assert "Connections: none configured" in (by_name["vecdsl_execute"].description or "")
            assert set(by_name["vecdsl_capabilities"].input_schema["properties"]) >= {"target", "eClass", "status"}
            assert set(by_name["vecdsl_execute"].input_schema["properties"]) == {
                "program", "connection", "parameters", "statement", "maxRows", "timeoutMs"}
            prompts = (await client.list_prompts()).prompts
            assert sorted(p.name for p in prompts) == ["fix_vecdsl_program", "write_vecdsl_program"]
            got = await client.get_prompt("write_vecdsl_program", {"target": "qdrant", "task": "find similar books"})
            text = got.messages[0].content.text  # type: ignore[union-attr]
            assert "vecdsl://samples/qdrant_demo" in text and "find similar books" in text
            got = await client.get_prompt("fix_vecdsl_program", {"program": "script x", "target": "duckdb"})
            assert "script x" in got.messages[0].content.text  # type: ignore[union-attr]
    run(scenario)


def test_resources() -> None:
    async def scenario() -> None:
        async with connect() as client:
            listed = {str(r.uri): r for r in (await client.list_resources()).resources}
            expected = ({f"vecdsl://spec/{k}" for k in SPEC_RESOURCES} | {f"vecdsl://coverage/{t}" for t in
                        engine.targets()} | {f"vecdsl://samples/{n}" for n in sample_names()})
            assert set(listed) == expected
            assert len(listed) == 4 + 14 + 28
            for uri in sorted(expected):
                contents = (await client.read_resource(uri)).contents
                assert len(contents) == 1 and contents[0].mime_type == listed[uri].mime_type
                text = contents[0].text  # type: ignore[union-attr]
                if uri.startswith("vecdsl://coverage/"):
                    document = json.loads(text)
                    assert document["vendor"] == uri.rsplit("/", 1)[1] and len(document["constructs"]) == 456
                    assert text.encode("utf-8") == engine.index_bytes(document["vendor"])
                elif uri.startswith("vecdsl://samples/"):
                    assert text.startswith("script ")
                elif uri == "vecdsl://spec/ir-schema":
                    assert "$defs" in json.loads(text)
                else:
                    assert len(text) > 1000
            if (ROOT / "spec" / "VecDSL-1.1.xtext").is_file():  # inside the repository: byte equality with spec/
                grammar = (await client.read_resource("vecdsl://spec/grammar")).contents[0]
                assert grammar.text.encode() == (ROOT / "spec" / "VecDSL-1.1.xtext").read_bytes()  # type: ignore[union-attr]
    run(scenario)


def test_validate() -> None:
    async def scenario() -> None:
        async with connect() as client:
            ok = structured(await client.call_tool("vecdsl_validate", {"program": demo()}))
            assert ok["valid"] and ok["checked"] == "language" and ok["admittedTargets"] == ["duckdb"]
            assert ok["statements"] == 14 and len(ok["irHash"]) == 64 and ok["diagnostics"] == []
            syntax = structured(await client.call_tool("vecdsl_validate", {"program": "script broken\nx: drop\n"}))
            assert not syntax["valid"] and syntax["errors"] == 1
            first = syntax["diagnostics"][0]
            assert (first["code"], first["detail"], first["line"], first["column"]) == (
                "VP000", "org.eclipse.xtext.diagnostics.Diagnostic.Syntax", 2, 8)
            linking = structured(await client.call_tool("vecdsl_validate", {
                "program": "script s\ncount in nowhere\n", "target": "duckdb"}))
            assert not linking["valid"] and any(d["code"] == "VV001" for d in linking["diagnostics"])
            excluded = structured(await client.call_tool("vecdsl_validate", {"program": demo(), "target": "qdrant"}))
            assert not excluded["valid"] and excluded["admitted"] is False
            assert [d["code"] for d in excluded["diagnostics"]] == ["VC004"]
            coverage = structured(await client.call_tool("vecdsl_validate", {"program": demo() + FUZZY,
                                                                             "target": "duckdb"}))
            codes = {(d["code"], d["statementLabel"]) for d in coverage["diagnostics"]}
            assert coverage["valid"] and ("VC001", "typos") in codes and ("VC003", "typos") in codes
            vc001 = next(d for d in coverage["diagnostics"] if d["code"] == "VC001")
            assert vc001["line"] == 60 and vc001["construct"] == "KeywordSearch.fuzziness"
            unknown = await client.call_tool("vecdsl_validate", {"program": demo(), "target": "nosuchdb"})
            assert unknown.is_error and structured(unknown)["error"]["code"] == "VC005"
    run(scenario)


def test_explain() -> None:
    async def scenario() -> None:
        async with connect() as client:
            program = demo().replace("targets [ duckdb ]\n", "targets [ duckdb, qdrant ]\n")
            out = structured(await client.call_tool("vecdsl_explain", {"program": program, "statement": "similar"}))
            assert [t["target"] for t in out["targets"]] == ["duckdb", "qdrant"]
            assert [t["runnable"] for t in out["targets"]] == [True, False]  # qdrant: VC003 on connectLocal
            for target in out["targets"]:
                assert target["ok"] and len(target["statements"]) == 1
                statement = target["statements"][0]
                assert statement["runnable"] is True
                assert (statement["label"], statement["statement"], statement["kind"], statement["line"]) == (
                    "similar", "Method VectorSearch", "ROWS", 34)
                assert all(c["status"] != "native" for c in statement["constructs"])  # summary
            full = structured(await client.call_tool("vecdsl_explain", {
                "program": demo(), "targets": ["duckdb"], "statement": 4, "detail": "full"}))
            cells = full["targets"][0]["statements"][0]["constructs"]
            native = next(c for c in cells if c["construct"] == "Method VectorSearch")
            assert native["status"] == "native" and set(native["calls"]) == {"python", "typescript", "java"}
            excluded = structured(await client.call_tool("vecdsl_explain", {"program": demo(),
                                                                            "targets": ["pinecone"]}))
            assert excluded["targets"][0]["ok"] is False and excluded["targets"][0]["admitted"] is False
            broken = await client.call_tool("vecdsl_explain", {"program": "script broken\nx: drop\n"})
            assert broken.is_error and structured(broken)["error"]["code"] == "VP000"
            missing = await client.call_tool("vecdsl_explain", {"program": demo(), "statement": "nope"})
            assert missing.is_error and structured(missing)["error"]["code"] == "VB001"
    run(scenario)


def test_capabilities() -> None:
    async def scenario() -> None:
        async with connect() as client:
            everything = structured(await client.call_tool("vecdsl_capabilities", {"target": "duckdb", "limit": 1000}))
            assert everything["matched"] == everything["returned"] == everything["summary"]["rows"] == 456
            index = json.loads(engine.index_bytes("duckdb"))
            assert everything["index"]["sourceSha256"] == index["sourceSha256"]
            assert everything["index"]["fileSha256"] == hashlib.sha256(engine.index_bytes("duckdb")).hexdigest()
            assert sum(everything["summary"][s] for s in engine.STATUSES) == 456
            hybrid = structured(await client.call_tool("vecdsl_capabilities", {
                "target": "qdrant", "eClass": "HybridSearch", "status": ["unsupported"]}))
            assert hybrid["matched"] > 0
            assert all(r["eClass"] == "HybridSearch" and r["status"] == "unsupported" for r in hybrid["rows"])
            page = structured(await client.call_tool("vecdsl_capabilities", {"target": "duckdb", "limit": 10,
                                                                             "offset": 450}))
            assert page["returned"] == 6 and page["offset"] == 450
            first = await client.call_tool("vecdsl_capabilities", {"target": "duckdb"})
            assert structured(first)["returned"] == 50 and structured(first)["matched"] == 456
            named = structured(await client.call_tool("vecdsl_capabilities", {"target": "duckdb",
                                                                              "construct": "fuzziness"}))
            assert [r["construct"] for r in named["rows"]] == ["KeywordSearch.fuzziness"]
            bad = await client.call_tool("vecdsl_capabilities", {"target": "duckdb", "status": ["nope"]})
            assert bad.is_error  # rejected by the input schema
    run(scenario)


def test_generate() -> None:
    async def scenario() -> None:
        async with connect() as client:
            for host, program_file in (("python", "duckdb/python/product_catalog.py"),
                                       ("typescript", "duckdb/typescript/src/productCatalog.ts"),
                                       ("java", None)):
                out = structured(await client.call_tool("vecdsl_generate", {"program": demo(), "target": "duckdb",
                                                                            "host": host}))
                paths = [f["path"] for f in out["files"]]
                assert out["host"] == host and all(p.startswith("duckdb/") for p in paths)
                if program_file:
                    assert program_file in paths
                manifest = out["manifest"]
                assert (manifest["irHash"], manifest["target"], manifest["lang"]) == (out["irHash"], "duckdb", host)
                assert sorted((f["path"], f["sha256"]) for f in out["files"]) == sorted(
                    (f["path"], f["sha256"]) for f in manifest["files"])
                assert out["refusals"] == []
            refused = structured(await client.call_tool("vecdsl_generate", {"program": demo() + MANHATTAN,
                                                                            "target": "duckdb"}))
            assert [(r["statement"], r["path"]) for r in refused["refusals"]] == [
                ("createSignals", "duckdb/python/product_catalog.py")]
            assert any(d["code"] == "VC003" for d in refused["diagnostics"])
            excluded = await client.call_tool("vecdsl_generate", {"program": demo(), "target": "qdrant"})
            assert excluded.is_error and structured(excluded)["error"]["code"] == "VC004"
            assert excluded.content[0].text.startswith("error VC004: ")  # type: ignore[union-attr]
            broken = await client.call_tool("vecdsl_generate", {"program": "script b\nx: drop\n", "target": "duckdb"})
            error = structured(broken)["error"]
            assert broken.is_error and error["code"] == "VP000" and error["diagnostics"][0]["line"] == 2
    run(scenario)


def test_execute_without_connection() -> None:
    async def scenario() -> None:
        async with connect() as client:
            result = await client.call_tool("vecdsl_execute", {"program": demo()})
            error = structured(result)["error"]
            assert result.is_error and error["code"] == "VN000" and error["data"]["connections"] == []
    run(scenario)


def test_execute_tutorial_with_writes(tmp_path: Path) -> None:
    """The README tutorial through MCP: keys 1, 2, 4 with scores 1.0, 0.977841, 0.754831."""
    async def scenario() -> None:
        env = {"VECDSL_MCP_URL": "vecdsl:duckdb::memory:"}
        async with connect("--allow-write", "--row-limit", "2", env=env, cwd=str(tmp_path)) as client:
            tools = {t.name: t for t in (await client.list_tools()).tools}
            assert tools["vecdsl_execute"].annotations.destructive_hint is True
            out = structured(await client.call_tool("vecdsl_execute", {"program": demo(), "maxRows": 2}))
            assert out["readOnly"] is False and out["rowLimit"] == 2 and out["target"] == "duckdb"
            labels = [s["label"] for s in out["statements"]]
            assert labels[:5] == ["connectLocal", "dropOld", "createProducts", "seed", "similar"] and len(labels) == 14
            similar = next(s for s in out["statements"] if s["label"] == "similar")
            assert similar["rowCount"] == 3 and similar["truncated"] is True and len(similar["rows"]) == 2
            assert out["statements"][0]["skippedReason"]
            assert next(s for s in out["statements"] if s["label"] == "seed")["counts"]
            too_many = await client.call_tool("vecdsl_execute", {"program": demo(), "maxRows": 3})
            assert too_many.is_error and structured(too_many)["error"]["code"] == "VB002"
        async with connect("--allow-write", env=env, cwd=str(tmp_path)) as client:
            out = structured(await client.call_tool("vecdsl_execute", {"program": demo()}))
            assert similar_of(out) == EXPECTED_SIMILAR
            similar = next(s for s in out["statements"] if s["label"] == "similar")
            assert similar["truncated"] is False and similar["provenance"]["native"] > 0
            assert similar["rows"][0]["fields"] == {"title": "Milvus in action: vector database design",
                                                    "category": "books", "price": 39.5}
            # the keys of an auto-id collection come back in the order of the records, up to the row limit
            keyed = ("script s\ncreateNotes: create collection notes auto-id { primary id field id type bigint field title type varchar }\n"
                     'seed: insert into notes values [ { title: "a" }, { title: "b" }, { title: "c" } ]\n')
            out = structured(await client.call_tool("vecdsl_execute", {"program": keyed}))
            assert out["statements"][1]["generatedKeys"] == [1, 2, 3] and out["statements"][1]["truncated"] is False
            out = structured(await client.call_tool("vecdsl_execute", {"program": keyed, "statement": "seed", "maxRows": 2}))
            assert out["statements"][0]["generatedKeys"] == [4, 5] and out["statements"][0]["truncated"] is True
            # one statement with a bound parameter, then a value of the wrong type
            again = structured(await client.call_tool("vecdsl_execute", {
                "program": SEED_ONLY + "similar: vector-search in products top 3 query vector $queryVector using "
                "embedding output [title]\n", "statement": "similar", "parameters": {"queryVector": [0.0, 0.1, 0.9, 0.3]}}))
            assert again["statements"][0]["rows"][0]["key"] == 3
            wrong = await client.call_tool("vecdsl_execute", {"program": demo(), "statement": "similar",
                                                              "parameters": {"maxPrice": "cheap"}})
            assert wrong.is_error and structured(wrong)["error"]["code"] == "VB002"
            refused = await client.call_tool("vecdsl_execute", {"program": demo() + MANHATTAN,
                                                                "statement": "createSignals"})
            error = structured(refused)["error"]
            assert refused.is_error and error["code"] == "VC003" and "manhattan" in error["message"]
    run(scenario)


def test_execute_read_only(tmp_path: Path) -> None:
    """Read-only by default: writing programs are refused (VC007), reading statements run, VC001 is returned."""
    database = tmp_path / "catalog.duckdb"
    config = tmp_path / "vecdsl-mcp.toml"
    config.write_text(f'row_limit = 50\ntimeout_ms = 20000\n\n[connections.catalog]\nurl = "vecdsl:duckdb:'
                      f'{database.as_posix()}"\ndescription = "tutorial catalogue"\n', encoding="utf-8")
    locked = tmp_path / "locked.toml"
    locked.write_text(config.read_text(encoding="utf-8").replace("[connections.catalog]\n",
                                                                 "[connections.catalog]\nread_only = true\n"),
                      encoding="utf-8")

    async def scenario() -> None:
        async with connect("--config", str(config), "--allow-write", cwd=str(tmp_path)) as client:
            seeded = structured(await client.call_tool("vecdsl_execute", {"program": SEED_ONLY}))
            assert [s["label"] for s in seeded["statements"]][-1] == "seed"
        async with connect("--config", str(locked), "--allow-write", cwd=str(tmp_path)) as client:
            refused = await client.call_tool("vecdsl_execute", {"program": demo()})
            error = structured(refused)["error"]
            assert refused.is_error and error["code"] == "VC007" and "read_only" in error["message"]
        async with connect("--config", str(config), cwd=str(tmp_path)) as client:
            tools = {t.name: t for t in (await client.list_tools()).tools}
            assert "catalog (duckdb, read-only)" in (tools["vecdsl_execute"].description or "")
            refused = await client.call_tool("vecdsl_execute", {"program": demo()})
            error = structured(refused)["error"]
            assert refused.is_error and error["code"] == "VC007"
            assert error["data"]["writingStatements"] == ["dropOld", "createProducts", "seed", "reprice", "removeOne"]
            assert error["diagnostics"][0]["detail"] == "vecdsl.mcp.readOnly"
            out = structured(await client.call_tool("vecdsl_execute", {"program": demo(), "statement": "similar",
                                                                       "connection": "catalog"}))
            assert out["readOnly"] is True and out["rowLimit"] == 50 and similar_of(out) == EXPECTED_SIMILAR
            count = structured(await client.call_tool("vecdsl_execute", {"program": demo(), "statement": "remaining"}))
            assert count["statements"][0]["value"] == 4
            vc001 = await client.call_tool("vecdsl_execute", {"program": demo() + FUZZY, "statement": "typos"})
            assert vc001.is_error and structured(vc001)["error"]["code"] in ("VC001", "VC003")
            assert structured(vc001)["error"]["code"] == "VC001"
            other = await client.call_tool("vecdsl_execute", {"program": demo(), "connection": "elsewhere"})
            assert other.is_error and structured(other)["error"]["code"] == "VN000"
            slow = await client.call_tool("vecdsl_execute", {"program": demo(), "statement": "similar",
                                                             "timeoutMs": 30000})
            assert slow.is_error and structured(slow)["error"]["code"] == "VB002"
    run(scenario)


@pytest.mark.parametrize("args", [["--row-limit", "0"], ["--config", "missing.toml"]])
def test_bad_configuration_stops_the_server(args: list[str], tmp_path: Path) -> None:
    import subprocess
    import sys

    from _client import server_env

    done = subprocess.run([sys.executable, "-m", "vecdsl_mcp", *args], cwd=tmp_path, env={**server_env(),
                          "PATH": __import__("os").environ.get("PATH", "")}, capture_output=True, text=True,
                          timeout=60, stdin=subprocess.DEVNULL)
    assert done.returncode == 2 and "configuration error" in done.stderr and done.stdout == ""
