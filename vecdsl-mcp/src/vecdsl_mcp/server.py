"""The vecDSL MCP server: five tools, the specification, the coverage matrices and the samples as resources, and two
prompts, over the vecdsl core (VDBC) and its toolchain."""

from __future__ import annotations

import json
import logging
from collections.abc import Callable
from importlib import resources
from typing import Annotated, Any, Literal

from mcp.server.mcpserver import MCPServer
from mcp.types import CallToolResult, TextContent, ToolAnnotations
from pydantic import BaseModel, Field

from . import __version__, engine, models
from .config import ServerConfig

logger = logging.getLogger("vecdsl_mcp")

SPEC_RESOURCES = {
    "grammar": ("VecDSL-1.1.xtext", "text/plain", "specification 1.1 grammar (Xtext): the normative syntax"),
    "grammar-reference": ("GRAMMAR.md", "text/markdown",
                          "specification 1.1 grammar reference: every rule with examples"),
    "ir-schema": ("vecdsl-ir-1.1.schema.json", "application/schema+json",
                  "JSON Schema of the vecDSL IR 1.1 (the serialized, normalized program)"),
    "semantics": ("SEMANTICS.md", "text/markdown",
                  "vecDSL semantics: canonical similarity, defaults, normalization, per-construct meaning"),
}

INSTRUCTIONS = """\
vecDSL is one validated language for 14 vector databases (chroma, duckdb, elasticsearch, lancedb, milvus, mongodb, \
opensearch, oracledb, pgvector, pinecone, qdrant, redis, vespa, weaviate). Work in this order:
1. Read vecdsl://spec/grammar-reference and a sample (vecdsl://samples/<target>_demo) before writing a program.
2. vecdsl_capabilities shows what a target supports (native), emulates (concealed) or refuses (unsupported).
3. vecdsl_validate checks a program; fix every error (code VP000 syntax, VV000 validation, VV001 reference) before \
anything else. With a target it also reports VC001 (construct unsupported on that target).
4. vecdsl_explain shows, per statement and target, how each construct maps (native, concealed, unsupported).
5. vecdsl_generate returns the native module (Python, TypeScript or Java) for one target.
6. vecdsl_execute runs a program on a connection the server operator configured; the server may be read-only.
Unsupported constructs are refused (VC001, VC003), never silently emulated. Errors carry a VDBC code in \
structuredContent.error.code."""

EXECUTE_DESCRIPTION = (
    "Run a program (or one statement) on a configured connection through the VDBC driver of its vendor. Statements "
    "run in document order; connection statements are skipped. A read-only server refuses programs whose selected "
    "statements write or create (VC007). Unsupported constructs and refused values are returned as errors (VC001, "
    "VC003), never emulated. Rows carry the key, the canonical similarity score (higher is better) and the output "
    "fields; vectors are not returned.")

_READ_ONLY_TOOL = ToolAnnotations(read_only_hint=True, destructive_hint=False, idempotent_hint=True,
                                  open_world_hint=False)

Program = Annotated[str, Field(description="the vecDSL program text (a script: 'script <name>' then statements)")]
Target = Annotated[str, Field(description="target id: chroma, duckdb, elasticsearch, lancedb, milvus, mongodb, "
                                          "opensearch, oracledb, pgvector, pinecone, qdrant, redis, vespa or weaviate")]
StatementSel = Annotated[str | int | None, Field(description="a statement label, or its 0-based index; omit for all")]


def _text(payload: dict[str, Any]) -> str:
    return json.dumps(payload, ensure_ascii=False, separators=(",", ":"))


def _ok(result: BaseModel) -> CallToolResult:
    payload = result.model_dump(mode="json")
    return CallToolResult(content=[TextContent(type="text", text=_text(payload))], structured_content=payload)


def error_result(failure: engine.ToolFailure) -> CallToolResult:
    payload = failure.payload().model_dump(mode="json")
    lines = [f"error {failure.code}: {failure.message}"]
    for d in failure.diagnostics[:20]:
        where = f" at {d.line}:{d.column}" if d.line is not None else ""
        lines.append(f"- {d.severity} {d.code} ({d.detail}){where}: {d.message}")
    lines.append(_text(payload))
    return CallToolResult(content=[TextContent(type="text", text="\n".join(lines))], structured_content=payload,
                          is_error=True)


def _call(work: Callable[[], BaseModel]) -> CallToolResult:
    from vecdsl import vdbc

    try:
        return _ok(work())
    except engine.ToolFailure as failure:
        return error_result(failure)
    except vdbc.Error as error:
        return error_result(engine.failure_of(error))
    except Exception as error:  # noqa: BLE001 - reported to the model as VI000, logged with the traceback
        logger.exception("internal error")
        return error_result(engine.ToolFailure("VI000", f"internal error of vecdsl-mcp: {type(error).__name__}: "
                                                        f"{error}"))


def _data(name: str) -> bytes:
    return resources.files("vecdsl_mcp").joinpath("data", name).read_bytes()


def sample_names() -> list[str]:
    folder = resources.files("vecdsl_mcp").joinpath("data", "samples")
    return sorted(e.name[: -len(".vecDSL")] for e in folder.iterdir() if e.name.endswith(".vecDSL"))


def build_server(config: ServerConfig) -> tuple[MCPServer, engine.Connections]:
    connections = engine.Connections(config)
    server = MCPServer("vecdsl-mcp", title="vecDSL", version=__version__, instructions=INSTRUCTIONS,
                       website_url="https://github.com/EvolVEC",
                       description="Validate, explain, generate and execute vecDSL programs for 14 vector databases")

    @server.tool(name="vecdsl_validate", title="Validate a vecDSL program", annotations=_READ_ONLY_TOOL)
    def vecdsl_validate(program: Program, target: Annotated[str | None, Field(
            description="optional target id; without it only the language is checked (syntax, references, "
                        "validation rules)")] = None) -> Annotated[CallToolResult, models.ValidateResult]:
        """Check a vecDSL program and return its diagnostics, each with a VDBC code, the validator's own code and
        a 1-based line and column. With a target, also the target's coverage (VC001 unsupported, VC002 generation
        pending), the targets line (VC004), the generator's refusals (VC003) and secret literals (VN002). A program
        with errors is a normal result (valid=false), not a tool error."""
        return _call(lambda: engine.validate(program, target))

    @server.tool(name="vecdsl_explain", title="Explain a program per statement and target", annotations=_READ_ONLY_TOOL)
    def vecdsl_explain(program: Program, targets: Annotated[list[str] | None, Field(
            description="target ids; default: the targets the program's targets line admits (all 14 without a "
                        "line)")] = None, statement: StatementSel = None,
            detail: Annotated[Literal["summary", "full"], Field(
                description="summary: only constructs that are not native; full: every construct with its "
                            "vendor calls per host")] = "summary") -> Annotated[CallToolResult, models.ExplainResult]:
        """For each target and each top-level statement: the statement's class, its result kind, whether it is
        runnable, and how each construct it uses maps to the target (native call, concealed emulation, unsupported,
        generation pending) with the coverage row's reason, documentation reference and vendor calls. A program with
        errors is a tool error (fix it with vecdsl_validate)."""
        return _call(lambda: engine.explain(program, targets, statement, detail))

    @server.tool(name="vecdsl_capabilities", title="Coverage rows of a target", annotations=_READ_ONLY_TOOL)
    def vecdsl_capabilities(target: Target, eClass: Annotated[str | None, Field(
            description="metamodel class, for example VectorSearch, HybridSearch, Create, Connection, "
                        "VectorIndex")] = None,
            status: Annotated[list[Literal["native", "concealed", "unsupported", "not-applicable", "pending"]] | None,
                              Field(description="keep rows with these statuses")] = None,
            construct: Annotated[str | None, Field(description="substring of the construct name, "
                                                               "case-insensitive")] = None,
            limit: Annotated[int, Field(ge=1, le=1000, description="rows of the page")] = 50,
            offset: Annotated[int, Field(ge=0)] = 0) -> Annotated[CallToolResult, models.CapabilitiesResult]:
        """The coverage matrix of one target as data: each row is a construct (a statement class, a concept or one
        attribute) with its status on the target (native, concealed, unsupported, not-applicable), the reason, the
        vendor documentation and the vendor calls per host. The summary counts every row of the target. A target
        has several hundred rows: filter by class, status or construct, or read page by page."""
        return _call(lambda: engine.capabilities(target, eClass, status, construct, limit, offset))

    @server.tool(name="vecdsl_generate", title="Generate the native module", annotations=_READ_ONLY_TOOL)
    def vecdsl_generate(program: Program, target: Target, host: Annotated[Literal["python", "typescript", "java"],
                        Field(description="host language of the module")] = "python"
                        ) -> Annotated[CallToolResult, models.GenerateResult]:
        """Generate the module of a program for one target and host language, exactly what
        `vecdsl gen --target <t> --lang <h> --manifest` writes: the files as text (the program, the vendor runtime,
        requirements, README) and the manifest (IR hash, target, host, toolchain version, SHA-256 per file). Calls
        the target cannot serve are reported as refusals (VC003); nothing is written to disk."""
        return _call(lambda: engine.generate(program, target, host))

    execute_annotations = ToolAnnotations(read_only_hint=not config.allow_write, destructive_hint=config.allow_write,
                                          idempotent_hint=False, open_world_hint=True)
    names = ", ".join(f"{c.name} ({c.vendor}{', read-only' if not config.writable(c) else ''})"
                      for c in config.connections.values()) or "none configured"

    @server.tool(name="vecdsl_execute", title="Execute a program through VDBC", annotations=execute_annotations,
                 description=EXECUTE_DESCRIPTION + f" Connections: {names}.")
    def vecdsl_execute(program: Program, connection: Annotated[str | None, Field(
            description="name of a connection from the server's configuration; may be omitted when there is "
                        "exactly one")] = None,
            parameters: Annotated[dict[str, Any] | None, Field(
                description="values for the program's $parameters, by name without '$'")] = None,
            statement: StatementSel = None,
            maxRows: Annotated[int | None, Field(ge=1, description="rows per result set, at most the server's "
                                                                   "row limit")] = None,
            timeoutMs: Annotated[int | None, Field(ge=1, description="at most the server's timeout")] = None
            ) -> Annotated[CallToolResult, models.ExecuteResult]:
        """Run a program through VDBC (the description is EXECUTE_DESCRIPTION)."""
        return _call(lambda: engine.execute(connections, program, connection, parameters, statement, maxRows,
                                            timeoutMs))

    _register_resources(server)
    _register_prompts(server)
    return server, connections


def _register_resources(server: MCPServer) -> None:
    for key, (file, mime, description) in SPEC_RESOURCES.items():
        def read(file: str = file) -> str:
            return _data(file).decode("utf-8")
        read.__name__ = f"spec_{key.replace('-', '_')}"
        server.resource(f"vecdsl://spec/{key}", name=f"spec/{key}", title=description.split(":")[0],
                        description=description, mime_type=mime)(_no_args(read))
    for target in engine.targets():
        def coverage(target: str = target) -> str:
            return engine.index_bytes(target).decode("utf-8")
        server.resource(f"vecdsl://coverage/{target}", name=f"coverage/{target}", title=f"Coverage matrix: {target}",
                        description=f"the coverage index of {target}: one row per construct with status, reason, "
                                    "reference and vendor calls (the vecDSL Capability Matrix as JSON)",
                        mime_type="application/json")(_no_args(coverage))
    for name in sample_names():
        def sample(name: str = name) -> str:
            return _data(f"samples/{name}.vecDSL").decode("utf-8")
        vendor, kind = name.rsplit("_", 1)
        server.resource(f"vecdsl://samples/{name}", name=f"samples/{name}", title=f"Sample: {name}",
                        description=f"a valid vecDSL program for {vendor} ({'short demo' if kind == 'demo' else 'every construct the target supports'})",
                        mime_type="text/plain")(_no_args(sample))


def _no_args(fn: Callable[..., str]) -> Callable[[], str]:
    def read() -> str:
        return fn()
    read.__name__ = fn.__name__
    return read


def _register_prompts(server: MCPServer) -> None:
    @server.prompt(name="write_vecdsl_program", title="Write a vecDSL program for a target")
    def write_vecdsl_program(target: str, task: str) -> str:
        """Write a vecDSL program that does a task on one target, checked with the server's tools."""
        return (
            f"Write a vecDSL program for the target {target} that does the following:\n\n{task}\n\n"
            f"Work like this:\n"
            f"1. Read the resources vecdsl://spec/grammar-reference and vecdsl://samples/{target}_demo; follow the "
            f"sample's style (labels, a targets [ {target} ] line, env(...) for secrets).\n"
            f"2. Call vecdsl_capabilities for {target} with the eClass of each statement you plan, and avoid "
            f"constructs whose status is unsupported.\n"
            f"3. Call vecdsl_validate with target {target}; fix every error and every VC001 warning, and repeat until "
            f"valid is true with no VC001.\n"
            f"4. Call vecdsl_explain for {target} and report which constructs are concealed (emulated).\n"
            f"Answer with the final program in a ```vecdsl code block and one line per concealed construct.")

    @server.prompt(name="fix_vecdsl_program", title="Fix a vecDSL program from its diagnostics")
    def fix_vecdsl_program(program: str, target: str) -> str:
        """Repair a vecDSL program until it validates for a target."""
        return (
            f"The vecDSL program below should run on {target}. Call vecdsl_validate with target {target}, then fix "
            "the program one diagnostic at a time, starting from the first error (VP000 syntax errors first, then "
            "VV001 references, VV000 rules, then VC001 constructs the target does not support: replace them with a "
            "supported construct or remove them, never leave them). Validate after each change. Answer with the "
            "fixed program in a ```vecdsl code block and a list of the changes.\n\n```vecdsl\n" + program + "\n```")
