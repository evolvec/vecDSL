"""The structured outputs of the five tools (each tool's outputSchema is the JSON Schema of its model) and the error
payload every tool returns in structuredContent when it fails."""

from __future__ import annotations

import warnings
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

# "construct" is the coverage index's own word for a row; the field shadows pydantic's deprecated BaseModel.construct
# classmethod, which nothing here uses (model_construct is the current name).
warnings.filterwarnings("ignore", message='Field name "construct" in ', category=UserWarning)

JsonValue = Any


class _Model(BaseModel):
    model_config = ConfigDict(extra="forbid")


# ---------------------------------------------------------------- shared


class Diagnostic(_Model):
    severity: Literal["error", "warning", "information"]
    code: str = Field(description="VDBC code (vdbc/SPEC.md 8.2): VP000 syntax, VV000 validation, VV001 unresolved "
                                  "reference, VC001 unsupported on the target, VC002 generation pending, VC003 refused "
                                  "value, VC004 target excluded, VC006 concealed, VN002 secret literal, ...")
    detail: str = Field(description="the component's own code: the validator's issue code, the Xtext syntax or "
                                    "linking code, vecdsl.coverage.unsupported, or the refused feature")
    message: str
    line: int | None = Field(None, description="1-based line in the program text")
    column: int | None = Field(None, description="1-based column")
    endLine: int | None = None
    endColumn: int | None = None
    statementIndex: int | None = Field(None, description="0-based index of the top-level statement")
    statementLabel: str | None = None
    construct: str | None = Field(None, description="the coverage-index construct the finding is about")  # type: ignore[assignment]


class ErrorInfo(_Model):
    code: str = Field(description="VDBC error code, for example VP000, VC001, VC004, VB002, VE000, VN000, VT000")
    category: str = Field(description="parse, validation, capability, binding, vendor, connection, timeout, state "
                                      "or internal")
    transient: bool = Field(description="true when a retry may succeed")
    message: str
    diagnostics: list[Diagnostic] = []
    data: dict[str, JsonValue] = Field(default_factory=dict, description="tool-specific details")


class ToolErrorResult(_Model):
    error: ErrorInfo


# ---------------------------------------------------------------- vecdsl_validate


class ValidateResult(_Model):
    valid: bool = Field(description="true when the program has no error (warnings allowed)")
    target: str | None = Field(description="the target checked, or null for a language-only check")
    checked: Literal["language", "target"] = Field(
        description="language: syntax, linking and validation only (no target given); target: also the target's "
                    "coverage, the targets line and the generator's refusals")
    admitted: bool | None = Field(description="whether the program's targets line admits the target; null for a "
                                              "language-only check")
    admittedTargets: list[str] | None = Field(
        description="the targets the program's targets line admits (all fourteen when it has none); null when the "
                    "program has errors")
    errors: int
    warnings: int
    diagnostics: list[Diagnostic]
    irHash: str | None = Field(description="SHA-256 of the canonical IR (PROTOCOL.md 5); null when there are errors")
    statements: int = Field(description="number of top-level statements; 0 when there are errors")


# ---------------------------------------------------------------- vecdsl_explain


class ConstructCell(_Model):
    construct: str = Field(description="coverage-index construct, for example 'Method VectorSearch' or "  # type: ignore[assignment]
                                       "'VectorSearch.filter'")
    status: Literal["native", "concealed", "unsupported", "not-applicable"] = Field(
        description="native: a direct vendor call; concealed: emulated by the generated code; unsupported: refused; "
                    "not-applicable: does not arise on this target")
    generationPending: bool
    reason: str | None = None
    reference: str | None = Field(None, description="the vendor documentation the row cites")
    calls: dict[str, str] = Field(default_factory=dict, description="the vendor calls per host language "
                                                                    "(python, typescript, java)")


class StatementExplanation(_Model):
    index: int
    label: str | None
    statement: str = Field(description="the statement's class row, for example 'Method VectorSearch'")
    kind: str = Field(description="result kind: ROWS, COUNT, VALUE, DONE, BATCH or SKIPPED (connection statements)")
    line: int | None
    runnable: bool = Field(description="false when a finding would make execution refuse the statement")
    counts: dict[str, int] = Field(description="constructs of the statement by status")
    constructs: list[ConstructCell] = Field(description="detail 'full': every construct; detail 'summary': only "
                                                        "those that are not native")
    findings: list[Diagnostic]


class TargetExplanation(_Model):
    target: str
    ok: bool = Field(description="false when the program cannot be prepared for this target (see diagnostics)")
    admitted: bool
    runnable: bool = Field(description="every statement runnable on this target")
    counts: dict[str, int] = Field(description="constructs of the whole program by status")
    diagnostics: list[Diagnostic] = Field(description="the program's findings for this target")
    statements: list[StatementExplanation]


class ExplainResult(_Model):
    irHash: str | None
    detail: Literal["summary", "full"]
    targets: list[TargetExplanation]


# ---------------------------------------------------------------- vecdsl_capabilities


class CoverageRow(_Model):
    construct: str  # type: ignore[assignment]
    eClass: str | None = Field(None, description="the metamodel class of the construct")
    feature: str | None = Field(None, description="the attribute of the class, null for the class row")
    status: Literal["native", "concealed", "unsupported", "not-applicable"]
    pending: str = Field(description="'none', or 'construct' when generation is pending")
    reason: str | None = None
    reference: str | None = None
    calls: dict[str, str] = Field(default_factory=dict)
    notes: str | None = None


class CapabilitiesResult(_Model):
    target: str
    index: dict[str, str] = Field(description="identity of the coverage index: source (the COVERAGE.md), "
                                              "sourceSha256, fileSha256")
    summary: dict[str, int] = Field(description="all rows of the target by status, plus 'pending' and 'rows'")
    matched: int = Field(description="rows that match the filters")
    returned: int
    offset: int
    rows: list[CoverageRow]


# ---------------------------------------------------------------- vecdsl_generate


class GeneratedFile(_Model):
    path: str = Field(description="relative path, '/' separators, beginning with the vendor id")
    content: str
    sha256: str


class Refusal(_Model):
    statement: str | None
    index: int | None
    feature: str
    message: str
    path: str
    line: int


class GenerateResult(_Model):
    target: str
    host: Literal["python", "typescript", "java"]
    irHash: str
    files: list[GeneratedFile]
    manifest: dict[str, JsonValue] = Field(description="vecdsl-manifest.json as `vecdsl gen --manifest` writes it "
                                                       "(PROTOCOL.md 6)")
    refusals: list[Refusal] = Field(description="calls in the module that raise at run time (VC003)")
    diagnostics: list[Diagnostic] = Field(description="warnings: VC001 unsupported constructs, VC003 refusals")


# ---------------------------------------------------------------- vecdsl_execute


class HitOut(_Model):
    key: JsonValue
    score: float | None = Field(None, description="canonical similarity, higher is better")
    fields: dict[str, JsonValue]


class StatementOutcome(_Model):
    index: int
    label: str | None
    construct: str  # type: ignore[assignment]
    kind: str
    elapsedMs: float
    provenance: dict[str, int] = Field(description="constructs of the statement by status (native, concealed)")
    rows: list[HitOut] | None = None
    rowCount: int | None = None
    truncated: bool | None = Field(None, description="true when rows or generated keys were cut at the row limit")
    total: int | None = None
    groups: list[dict[str, JsonValue]] | None = None
    aggregations: dict[str, JsonValue] | None = None
    counts: dict[str, int] | None = None
    generatedKeys: list[JsonValue] | None = Field(None, description="the keys an insert into an auto-id collection gave its records, in "
                                                  "their order; at most as many as the row limit, and then truncated is true")
    value: JsonValue = None
    applied: bool | None = None
    details: dict[str, JsonValue] | None = None
    skippedReason: str | None = None


class ExecuteResult(_Model):
    connection: str
    target: str
    readOnly: bool = Field(description="true when the server refuses statements that write on this connection")
    rowLimit: int
    timeoutMs: int
    statements: list[StatementOutcome]
    warnings: list[Diagnostic]
