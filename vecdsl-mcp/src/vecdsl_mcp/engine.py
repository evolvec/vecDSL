"""The work behind the five tools, independent of MCP: each function returns a result model or raises ToolFailure,
which the server turns into an MCP tool error carrying the VDBC code (server.py)."""

from __future__ import annotations

import hashlib
import json
import threading
from collections import Counter
from collections.abc import Callable, Mapping, Sequence
from importlib import resources
from typing import Any

from vecdsl import vdbc

from . import _bridge, models
from .config import ConnectionConfig, ServerConfig

HOSTS = ("python", "typescript", "java")
_HOST_ALIASES = {"py": "python", "ts": "typescript", "python": "python", "typescript": "typescript", "java": "java"}
STATUSES = ("native", "concealed", "unsupported", "not-applicable")
_READ_KINDS = (vdbc.ResultKind.ROWS, vdbc.ResultKind.VALUE, vdbc.ResultKind.SKIPPED)
_SYNTAX = "org.eclipse.xtext.diagnostics.Diagnostic.Syntax"
_LINKING = "org.eclipse.xtext.diagnostics.Diagnostic.Linking"
_COVERAGE = "vecdsl.coverage.unsupported"
_CATEGORY = {"VP": "parse", "VV": "validation", "VC": "capability", "VB": "binding", "VE": "vendor",
             "VN": "connection", "VT": "timeout", "VS": "state", "VI": "internal"}
_TRANSIENT = {"VE001", "VN000", "VN001", "VT000", "VT001", "VT002"}
LANGUAGE_CHECK_TARGET = "duckdb"
"""The target a language-only check is sent with: any of the fourteen gives the same syntax, linking and validation
issues; its coverage warnings and its targets-line answer are dropped."""


class ToolFailure(Exception):
    """A failure the model should read: a VDBC code, a message, diagnostics and tool-specific data."""

    def __init__(self, code: str, message: str, diagnostics: Sequence[models.Diagnostic] = (),
                 data: Mapping[str, Any] | None = None, transient: bool | None = None) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.diagnostics = list(diagnostics)
        self.data = dict(data or {})
        self.transient = code in _TRANSIENT if transient is None else transient

    def payload(self) -> models.ToolErrorResult:
        return models.ToolErrorResult(error=models.ErrorInfo(
            code=self.code, category=_CATEGORY.get(self.code[:2], "internal"), transient=self.transient,
            message=self.message, diagnostics=self.diagnostics, data=self.data))


# ---------------------------------------------------------------- conversions


def targets() -> list[str]:
    """The fourteen target ids, from the coverage index files the core ships."""
    names = [entry.name for entry in resources.files("vecdsl._index").iterdir() if entry.name.endswith(".json")]
    return sorted(name[: -len(".json")] for name in names)


def _check_target(target: str) -> str:
    known = targets()
    if target not in known:
        raise ToolFailure("VC005", f"unknown target {target!r}; the targets are {', '.join(known)}",
                          data={"targets": known})
    return target


def _diagnostic(d: vdbc.Diagnostic) -> models.Diagnostic:
    r = d.range
    return models.Diagnostic(severity=d.severity.value, code=d.code, detail=d.detail, message=d.message,
                             line=r.line if r else None, column=r.column if r else None,
                             endLine=r.end_line if r else None, endColumn=r.end_column if r else None,
                             statementIndex=d.statement_index, statementLabel=d.statement_label,
                             construct=d.construct)


def _vdbc_code(code: str) -> str:
    if code == _SYNTAX:
        return "VP000"
    if code == _LINKING:
        return "VV001"
    if code == _COVERAGE:
        return "VC001"
    return "VV000"


def _raw_diagnostic(item: Mapping[str, Any]) -> models.Diagnostic:
    code = str(item.get("code"))
    return models.Diagnostic(severity=str(item.get("severity", "error")), code=_vdbc_code(code), detail=code,
                             message=str(item.get("message")), line=item.get("line"), column=item.get("column"))


def failure_of(error: vdbc.Error, **data: Any) -> ToolFailure:
    """A VDBC exception as a tool failure; the code, the transient flag and the diagnostics are the core's."""
    message = str(error)
    if isinstance(error, vdbc.ExecutionError):
        data.setdefault("failedStatement", {"index": error.failed_index, "label": error.failed_label})
        data.setdefault("completedStatements", [r.label if r.label is not None else r.index for r in error.completed])
    vendor = next((d.vendor for d in error.diagnostics if d.vendor is not None), None)
    if vendor is not None:
        data.setdefault("vendor", {"code": vendor.code, "message": vendor.message, "type": vendor.exception_type})
    return ToolFailure(error.code, message, [_diagnostic(d) for d in error.diagnostics], data, error.transient)


def _program_targets(ir: Mapping[str, Any] | None) -> list[str] | None:
    if not isinstance(ir, Mapping):
        return None
    listed = [t for t in (ir.get("program", {}).get("targets") or []) if isinstance(t, str)]
    known = targets()
    admitted = [t for t in listed if t in known]
    return admitted if admitted else known


def _counts(statuses: Sequence[str]) -> dict[str, int]:
    found = Counter(statuses)
    return {status: found.get(status, 0) for status in (*STATUSES, "pending")}


# ---------------------------------------------------------------- vecdsl_validate


def validate(program: str, target: str | None = None) -> models.ValidateResult:
    if target is None:
        answer = _prepare_raw(program, LANGUAGE_CHECK_TARGET)
        diagnostics = [_raw_diagnostic(d) for d in answer.get("diagnostics") or [] if d.get("code") != _COVERAGE]
        errors = sum(1 for d in diagnostics if d.severity == "error")
        ir = answer.get("ir") if errors == 0 else None
        methods = ir.get("program", {}).get("methods", []) if isinstance(ir, Mapping) else []
        return models.ValidateResult(
            valid=errors == 0, target=None, checked="language", admitted=None,
            admittedTargets=_program_targets(ir), errors=errors, warnings=len(diagnostics) - errors,
            diagnostics=diagnostics, irHash=answer.get("irHash") if errors == 0 else None, statements=len(methods))
    _check_target(target)
    try:
        prepared = vdbc.prepare(program, target)
    except vdbc.PrepareError as error:
        diagnostics = [_diagnostic(d) for d in error.diagnostics]
        errors = sum(1 for d in diagnostics if d.severity == "error")
        return models.ValidateResult(
            valid=False, target=target, checked="target", admitted=not any(d.code == "VC004" for d in diagnostics),
            admittedTargets=None, errors=errors, warnings=len(diagnostics) - errors, diagnostics=diagnostics,
            irHash=None, statements=0)
    except vdbc.Error as error:
        raise failure_of(error) from error
    diagnostics = [_diagnostic(d) for d in prepared.diagnostics()]
    errors = sum(1 for d in diagnostics if d.severity == "error")
    ir_hash = getattr(prepared, "_ir_hash", lambda: None)()
    return models.ValidateResult(
        valid=errors == 0, target=target, checked="target", admitted=True,
        admittedTargets=_program_targets(prepared.ir()), errors=errors, warnings=len(diagnostics) - errors,
        diagnostics=diagnostics, irHash=ir_hash, statements=len(prepared.statements()))


def _prepare_raw(program: str, target: str, host: str | None = None, generate: bool = False) -> dict[str, Any]:
    try:
        return _bridge.prepare(program, target, host, generate)
    except vdbc.Error as error:
        raise failure_of(error) from error


# ---------------------------------------------------------------- vecdsl_explain


def _select(statement: str | int | None, infos: Sequence[vdbc.StatementInfo]) -> set[int] | None:
    if statement is None:
        return None
    for info in infos:
        if info.label == statement or (isinstance(statement, int) and info.index == statement) or (
                isinstance(statement, str) and statement.isdigit() and info.index == int(statement)):
            return {info.index}
    labels = [i.label if i.label is not None else f"#{i.index}" for i in infos]
    raise ToolFailure("VB001", f"the program has no statement {statement!r}; its statements are {', '.join(labels)}",
                      data={"statements": labels})


def explain(program: str, targets_: Sequence[str] | None = None, statement: str | int | None = None,
            detail: str = "summary") -> models.ExplainResult:
    if detail not in ("summary", "full"):
        raise ToolFailure("VB002", f"detail must be 'summary' or 'full', not {detail!r}")
    language = validate(program)
    if not language.valid:
        raise ToolFailure(language.diagnostics[0].code if language.diagnostics else "VV000",
                          f"the program has {language.errors} error(s); fix them with vecdsl_validate first",
                          language.diagnostics)
    chosen = list(targets_) if targets_ else list(language.admittedTargets or targets())
    for target in chosen:
        _check_target(target)
    explained: list[models.TargetExplanation] = []
    for target in chosen:
        try:
            prepared = vdbc.prepare(program, target)
        except vdbc.PrepareError as error:
            diagnostics = [_diagnostic(d) for d in error.diagnostics]
            explained.append(models.TargetExplanation(
                target=target, ok=False, admitted=not any(d.code == "VC004" for d in diagnostics), runnable=False,
                counts=_counts([]), diagnostics=diagnostics, statements=[]))
            continue
        except vdbc.Error as error:
            raise failure_of(error, target=target) from error
        report = prepared.report()
        runnable_of = {r.index: r.runnable for r in report.statements}
        infos = prepared.statements()
        wanted = _select(statement, infos)
        statements: list[models.StatementExplanation] = []
        program_statuses: list[str] = []
        for info in infos:
            statuses = ["pending" if e._generation_pending else e.status.value for e in info.provenance]
            program_statuses.extend(statuses)
            if wanted is not None and info.index not in wanted:
                continue
            cells = [models.ConstructCell(construct=e.construct, status=e.status.value,
                                          generationPending=e._generation_pending, reason=e.reason,
                                          reference=e.reference, calls=dict(e.calls))
                     for e in info.provenance
                     if detail == "full" or e.status.value != "native" or e._generation_pending]
            if detail == "summary":
                cells = [c for c in cells if c.status != "not-applicable" or c.generationPending]
            first = info.provenance[0].range if info.provenance and info.provenance[0].range else None
            statements.append(models.StatementExplanation(
                index=info.index, label=info.label, statement=info.construct, kind=info.kind.value,
                line=first.line if first else None, runnable=runnable_of.get(info.index, False),
                counts=_counts(statuses), constructs=cells, findings=[_diagnostic(d) for d in info.findings]))
        explained.append(models.TargetExplanation(
            target=target, ok=True, admitted=True, runnable=report.runnable, counts=_counts(program_statuses),
            diagnostics=[_diagnostic(d) for d in prepared.diagnostics()], statements=statements))
    return models.ExplainResult(irHash=language.irHash, detail=detail, targets=explained)


# ---------------------------------------------------------------- vecdsl_capabilities


def _index_document(target: str) -> tuple[dict[str, Any], str]:
    data = resources.files("vecdsl._index").joinpath(f"{target}.json").read_bytes()
    return json.loads(data.decode("utf-8")), hashlib.sha256(data).hexdigest()


def index_bytes(target: str) -> bytes:
    return resources.files("vecdsl._index").joinpath(f"{_check_target(target)}.json").read_bytes()


def capabilities(target: str, e_class: str | None = None, status: Sequence[str] | str | None = None,
                 construct: str | None = None, limit: int = 50, offset: int = 0) -> models.CapabilitiesResult:
    _check_target(target)
    wanted: set[str] | None = None
    if status is not None:
        wanted = {status} if isinstance(status, str) else set(status)
        bad = wanted - {*STATUSES, "pending"}
        if bad:
            raise ToolFailure("VB002", f"unknown status {', '.join(sorted(bad))}; use {', '.join(STATUSES)} or pending")
    if not 1 <= limit <= 1000 or offset < 0:
        raise ToolFailure("VB002", "limit must be 1 to 1000 and offset 0 or more")
    document, file_sha = _index_document(target)
    rows = document["constructs"]
    summary = Counter(str(r["status"]) for r in rows)
    matched = []
    for row in rows:
        if e_class is not None and str(row.get("eClass") or "").lower() != e_class.lower():
            continue
        if wanted is not None and row["status"] not in wanted and not (
                "pending" in wanted and row.get("pending") != "none"):
            continue
        if construct is not None and construct.lower() not in str(row["construct"]).lower():
            continue
        matched.append(row)
    page = matched[offset: offset + limit]
    out = [models.CoverageRow(construct=r["construct"], eClass=r.get("eClass"), feature=r.get("feature"),
                              status=r["status"], pending=r.get("pending", "none"), reason=r.get("reason"),
                              reference=r.get("reference"),
                              calls={k: str(v) for k, v in (r.get("calls") or {}).items() if v is not None},
                              notes=r.get("notes")) for r in page]
    return models.CapabilitiesResult(
        target=target, index={"source": document["source"], "sourceSha256": document["sourceSha256"],
                              "fileSha256": file_sha},
        summary={**{s: summary.get(s, 0) for s in STATUSES},
                 "pending": sum(1 for r in rows if r.get("pending") != "none"), "rows": len(rows)},
        matched=len(matched), returned=len(out), offset=offset, rows=out)


# ---------------------------------------------------------------- vecdsl_generate


def generate(program: str, target: str, host: str = "python") -> models.GenerateResult:
    _check_target(target)
    lang = _HOST_ALIASES.get(host)
    if lang is None:
        raise ToolFailure("VB002", f"unknown host {host!r}; use python, typescript or java")
    answer = _prepare_raw(program, target, lang, True)
    diagnostics = [_raw_diagnostic(d) for d in answer.get("diagnostics") or []]
    errors = [d for d in diagnostics if d.severity == "error"]
    if errors:
        code = errors[0].code if all(e.code == errors[0].code for e in errors) else errors[0].code
        raise ToolFailure(code, f"the program has {len(errors)} error(s): {errors[0].message}", diagnostics)
    if not answer.get("admitted", True):
        raise ToolFailure("VC004", f"the program's targets line excludes the target {target}",
                          [models.Diagnostic(severity="error", code="VC004", detail="VC004",
                                             message=f"the program's targets list excludes the target {target}")])
    module = answer.get("module") or {}
    refusals = [models.Refusal(statement=r.get("statement"), index=r.get("index"), feature=str(r.get("feature")),
                               message=str(r.get("message")), path=str(r.get("path")), line=int(r.get("line") or 0))
                for r in answer.get("refusals") or []]
    for refusal in refusals:
        diagnostics.append(models.Diagnostic(severity="warning", code="VC003", detail=refusal.feature,
                                             message=refusal.message, statementIndex=refusal.index,
                                             statementLabel=refusal.statement))
    files = [models.GeneratedFile(path=str(f["path"]), content=str(f["content"]),
                                  sha256=hashlib.sha256(str(f["content"]).encode("utf-8")).hexdigest())
             for f in module.get("files") or []]
    return models.GenerateResult(target=target, host=lang, irHash=str(answer.get("irHash")), files=files,
                                 manifest=dict(module.get("manifest") or {}), refusals=refusals,
                                 diagnostics=diagnostics)


# ---------------------------------------------------------------- vecdsl_execute


class Connections:
    """The configured connections, opened on first use and kept for the server's lifetime; one call at a time on
    each (a VDBC connection is used from one thread at a time, SPEC 6.3 item 12)."""

    def __init__(self, config: ServerConfig, connect: Callable[..., vdbc.Connection] = vdbc.connect) -> None:
        self.config = config
        self._connect = connect
        self._open: dict[str, vdbc.Connection] = {}
        self._locks = {name: threading.Lock() for name in config.connections}

    def resolve(self, name: str | None) -> ConnectionConfig:
        configured = self.config.connections
        if not configured:
            raise ToolFailure("VN000", "this server has no configured connection; vecdsl_execute needs one in the "
                                       "server's configuration (VECDSL_MCP_CONFIG or VECDSL_MCP_URL), never in a tool "
                                       "argument", data={"connections": []})
        if name is None:
            if len(configured) == 1:
                return next(iter(configured.values()))
            raise ToolFailure("VN000", "this server has several connections; name one: "
                                       + ", ".join(sorted(configured)), data={"connections": sorted(configured)})
        if name not in configured:
            raise ToolFailure("VN000", f"no configured connection {name!r}; the connections are "
                                       + ", ".join(sorted(configured)), data={"connections": sorted(configured)})
        return configured[name]

    def lock(self, name: str) -> threading.Lock:
        return self._locks[name]

    def get(self, entry: ConnectionConfig) -> vdbc.Connection:
        connection = self._open.get(entry.name)
        if connection is not None and not connection.closed:
            return connection
        try:
            connection = self._connect(entry.url, options=dict(entry.options) or None)
        except vdbc.Error as error:
            raise failure_of(error, connection=entry.name) from error
        self._open[entry.name] = connection
        return connection

    def close(self) -> None:
        for connection in self._open.values():
            try:
                connection.close()
            except Exception:  # noqa: BLE001 - closing at shutdown
                pass
        self._open.clear()


def _hits(result_set: vdbc.ResultSet, limit: int) -> tuple[list[models.HitOut], int, bool]:
    count = result_set.row_count()
    hits = result_set.fetch_many(limit)
    out = [models.HitOut(key=h.key, score=h.score, fields=dict(h.fields)) for h in hits]
    return out, count, count > len(out)


def _outcome(result: vdbc.StatementResult, limit: int) -> models.StatementOutcome:
    provenance = Counter(e.status.value for e in result.provenance if e.status.value in ("native", "concealed"))
    outcome = models.StatementOutcome(index=result.index, label=result.label, construct=result.construct,
                                      kind=result.kind.value, elapsedMs=round(result.elapsed_ms, 3),
                                      provenance={"native": provenance.get("native", 0),
                                                  "concealed": provenance.get("concealed", 0)})
    kind = result.kind
    if kind is vdbc.ResultKind.ROWS:
        result_set = result.rows()
        outcome.rows, outcome.rowCount, outcome.truncated = _hits(result_set, limit)
        outcome.total = result_set.total()
        groups = result_set.groups()
        if groups is not None:
            outcome.groups = [{"value": g.value, "keys": [h.key for h in g.hits][:limit]} for g in groups[:limit]]
        aggregations = result_set.aggregations()
        outcome.aggregations = dict(aggregations) if aggregations is not None else None
    elif kind is vdbc.ResultKind.COUNT:
        outcome.counts = dict(result.counts())
        keys = list(result.generated_keys())
        if keys:
            outcome.generatedKeys, outcome.truncated = keys[:limit], len(keys) > limit
    elif kind is vdbc.ResultKind.VALUE:
        outcome.value = _jsonable(result.value())
    elif kind is vdbc.ResultKind.DONE:
        outcome.applied = result.applied()
        outcome.details = _jsonable(dict(result.details()))
    elif kind is vdbc.ResultKind.SKIPPED:
        outcome.skippedReason = result.skipped_reason()
    elif kind is vdbc.ResultKind.BATCH:
        outcome.value = [_outcome(item, limit).model_dump(exclude_none=True) for item in result.items()]
    return outcome


def _jsonable(value: Any) -> Any:
    return json.loads(json.dumps(value, default=str))


def writes(infos: Sequence[vdbc.StatementInfo]) -> list[str]:
    """The statements that write or create: every kind but ROWS, VALUE and SKIPPED (connection statements, which VDBC
    never executes). BATCH counts as writing (a transaction may write)."""
    return [i.label if i.label is not None else f"#{i.index}" for i in infos if i.kind not in _READ_KINDS]


def execute(connections: Connections, program: str, connection: str | None = None,
            parameters: Mapping[str, Any] | None = None, statement: str | int | None = None,
            max_rows: int | None = None, timeout_ms: int | None = None) -> models.ExecuteResult:
    config = connections.config
    entry = connections.resolve(connection)
    limit = config.row_limit if max_rows is None else max_rows
    if not 1 <= limit <= config.row_limit:
        raise ToolFailure("VB002", f"maxRows must be between 1 and the server's row limit {config.row_limit}")
    timeout = config.timeout_ms if timeout_ms is None else timeout_ms
    if not 1 <= timeout <= config.timeout_ms:
        raise ToolFailure("VB002", f"timeoutMs must be between 1 and the server's timeout {config.timeout_ms}")
    read_only = not config.writable(entry)
    with connections.lock(entry.name):
        handle = connections.get(entry)
        try:
            prepared = handle.prepare(program)
        except vdbc.Error as error:
            raise failure_of(error, connection=entry.name) from error
        with prepared:
            infos = prepared.statements()
            chosen = _select(statement, infos)
            selected = [i for i in infos if chosen is None or i.index in chosen]
            if read_only:
                writing = writes(selected)
                if writing:
                    reason = ("the connection is marked read_only in the server configuration" if config.allow_write
                              else "the server was started without --allow-write")
                    raise ToolFailure(
                        "VC007", f"refused: statement(s) {', '.join(writing)} write or create, and {reason}; "
                        "run only reading statements (the 'statement' argument selects one)",
                        [models.Diagnostic(severity="error", code="VC007", detail="vecdsl.mcp.readOnly",
                                           message=f"statement {label} writes or creates and the connection is "
                                                   "read-only", statementLabel=label) for label in writing],
                        {"connection": entry.name, "readOnly": True, "writingStatements": writing})
            prepared.set_timeout(timeout)
            prepared.set_max_rows(limit)
            timer = threading.Timer(timeout / 1000.0, _cancel_quietly, (prepared,))
            timer.daemon = True
            timer.start()
            try:
                if chosen is None:
                    results = list(prepared.execute(None, dict(parameters or {})).results())
                else:
                    results = [prepared.execute(next(iter(chosen)), dict(parameters or {}))]
            except vdbc.Error as error:
                raise failure_of(error, connection=entry.name) from error
            finally:
                timer.cancel()
            warnings = [_diagnostic(d) for d in prepared.diagnostics() if d.severity is vdbc.Severity.WARNING]
            outcomes = [_outcome(r, limit) for r in results]
    return models.ExecuteResult(connection=entry.name, target=handle.target(), readOnly=read_only, rowLimit=limit,
                                timeoutMs=timeout, statements=outcomes, warnings=warnings)


def _cancel_quietly(prepared: vdbc.PreparedStatement) -> None:
    try:
        prepared.cancel()
    except vdbc.Error:
        pass  # VC007: the driver cannot cancel; its per-statement timeout still applies
