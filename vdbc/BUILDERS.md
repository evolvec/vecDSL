# vecDSL builders: typed host-language programs that are IR documents

Status: design 1, 24 November 2026, decision D25 of DECISIONS.md. Normative for the three builders
(Python, TypeScript, Java). The Python builder `vecdsl-builder` 0.1.0 implements it (`builders/python/`); since
24 November 2026 the TypeScript builder `@vecdsl/builder` 0.1.0 (`builders/typescript/`) and the
Java builder `io.github.evolvec.vecdsl:vecdsl-builder` 0.1.0 (`builders/java/`) implement it too (section 10). The key
words MUST, SHOULD and MAY are used as in BCP 14 [RFC2119].

## 1. Purpose and claim

A vecDSL program reaches the toolchain through three entry points: a `.vecDSL` text, a text embedded in a host-language
string (`vecdsl-lint/EMBEDDING.md`), and a builder, which is the typed host-language way to write the same program. A
builder lets an IDE complete a program, lets a type checker reject a wrong metric, a missing field or a node in the
wrong place, and gives an LLM a target it can emit and a checker can verify.

**Claim.** One IR, three entry points. The builder adds no semantics of its
own: every builder program is an IR document, and the toolchain checks it exactly as it checks parsed text. Section 9
says how the builder TCK tests this claim, and which parts of it still depend on the toolchain (section 12).

## 2. Layering

A builder has two layers, and a generic runtime under the first.

**(a) The node layer, generated.** One type per object `$def` of `spec/ir/vecdsl-ir-1.1.schema.json`, one enumeration
type per `E*` `$def` and `VendorId`, one union type per `X.any` `$def`. Nothing in this layer is written by hand; the
generator (`builders/generator/`) reads the schema and `spec/GRAMMAR.md` (section 4) and writes it deterministically
(byte-equal on a second run, `--check` for CI). A schema construct the generator cannot map is a listed gap, never
skipped silently; IR 1.1 has none (260 of 260 `$defs` covered: 59 enumerations, 131 node classes, 4 document-level
types `span`, `document`, `diagnostic`, `diagnostics`, and 66 unions).

**The generic runtime.** A small hand-written module per host that interprets the tables the generator writes (field,
JSON key, type code) to check values and to write JSON. It names no node, field or enumeration (Python:
`vecdsl_builder/_runtime.py`).

**(b) The ergonomic layer, hand-written and thin.** Short forms that only construct layer (a) objects and add no
meaning: the program as a list of statements (`program(name, targets=...).param(...).statement(label, node)`),
literals (`lit`, `vector`, `sparse`), slots (`param`, `env`), references (`ref("products").title` is
`"products.title"`), filters (`where`, `eq`, `neq`, `lt`, `lte`, `gt`, `gte`, `in_`, `contains`, `and_`, `or_`,
`not_`; `and_` nests to the left as the grammar's `{AndCondition.left=current}` does), query inputs (`query_vector`,
`query_text`), outputs (`output`) and inline records (`records`). A short form exists only where the grammar has one
obvious IR shape. Every result of layer (b) is a layer (a) object, so `to_ir()` of a program written with short forms
equals that of the same program written with nodes (the TCK runs both styles).

## 3. Names

The naming map is a function per host and kind of name (`builders/generator/vecdsl_buildergen/naming.py`); the table
of every `$def`, member and enumeration literal (`builders/NAMING.md`, about 1,430 rows) is written from it by the
generator, never typed.

| schema name | Python | TypeScript | Java |
|---|---|---|---|
| node `$def` `VectorSearch` | class `VectorSearch` | interface `VectorSearch`, args `VectorSearchArgs`, factory `vectorSearch` | record `VectorSearch` with `builder(...)` |
| union `QueryMethod.any` | alias `QueryMethodAny` | union type `QueryMethodAny` | sealed interface `QueryMethodAny` |
| document-level `span` | class `Span` | interface `Span` | record `Span` |
| enumeration `EMetric`, literal `cosine` | `EMetric.COSINE`, or the string `"cosine"` | `"cosine"` or `EMetric.COSINE` | `EMetric.COSINE`, `value()` gives `cosine` |
| member `topK`, `vecdsl-ir` | `top_k`, `vecdsl_ir` (snake case) | `topK`, `"vecdsl-ir"` (the JSON key as is) | `topK`, `vecdslIr` (camel case) |
| `$type` | class constant `TAG` | discriminant member `$type` | constant `TYPE` |

Reserved words take a trailing underscore: Python keywords (`async` becomes `async_` on BulkImport, Compact,
RefreshExternal and Restore; `from`, `class`, `import` would too), the names the runtime uses (`to_json`, `to_ir`,
`TAG`); Java keywords and contextual keywords (`default`, `class`, `record`, `var`, ...), record method names
(`hashCode`, `toString`, ...) and simple names of `java.lang` for types; TypeScript property names are never renamed,
because the TypeScript type describes the IR object itself, and type names avoid the global types (`Function`,
`Record`, ...). Python soft keywords (`type`, `match`, `case`) are valid identifiers and stay. An enumeration literal
becomes an upper-snake member (`deletion-protection` becomes `DELETION_PROTECTION`; a leading digit gets `V_`).

## 4. Required and optional members

The schema cannot say which members a builder must ask for: N1 makes every unwritten single-valued member `null` and
every key is present, and the Ecore model Xtext infers has no lower bounds (METAMODEL.md: every feature `0..1` or
`0..*`). The generator therefore takes required-ness from the grammar (D25): a member is **required** when every
derivation of its class assigns it. The generator parses each rule of `spec/GRAMMAR.md` (fragments inlined,
`(returns X)` rules and the actions `{T}` and `{T.f=current}` handled at their position) and computes, per class, the
intersection over its creation sites of the features assigned on every path. Flags (`?=`, N1 default `false`) and lists
(N1 default `[]`) are never required. IR 1.1 gives 176 required members in 110 classes, for example `VectorSearch`:
`collection`, `topK`, `input`, `output`; `Drop`: `target`; `Predicate`: `target`.

Every other member is optional with the N1 default of an unwritten member: `null`, `false`, an empty list or an empty
map. Hosts render this as keyword-only arguments without default (Python), required keys of `...Args` (TypeScript), or
parameters of `builder(...)` (Java).

The TCK checks the derivation against the samples: no required member is `null` in any parsed sample's IR.

## 5. What the builder checks, and what it leaves to the toolchain

| check | where | when |
|---|---|---|
| host type of each value, union membership (a `PayloadField` where an `OutputSpec` is expected), enumeration literals, required members | the type checker (mypy --strict, tsc --strict, javac) | while writing |
| the same, for code that runs without a type checker (an LLM's output, a notebook) | the runtime of layer (a), at construction (`BuilderError` naming class, field and expected type) | at construction |
| the qualified-name pattern of a reference (`^[^.#/]+(\.[^.#/]+)*(#[1-9][0-9]*)?$`) | the runtime | at construction |
| the whole IR document against the IR JSON Schema | `to_ir(validate=True)` (Python extra `schema`) | on request |
| names and linking (does `products.price` exist), the validator's well-formedness rules, the targets list, capability and pending rows, value refusals of the generators, binding | the toolchain and the VDBC core (`prepare_ir`, SPEC 6.4) | at prepare |

The builder MUST NOT repeat a rule of the validator, the linker or the coverage check: a second implementation could
disagree with the first, and the claim of section 1 would then be false. A builder program that type-checks can
therefore still be refused by `prepare_ir`, with the same diagnostic the text gets.

## 6. Output

`to_ir()` of the program node (`Script`) returns the IR document as the host's JSON value (Python `dict`, TypeScript
object, Java `Map`):

- `"vecdsl-ir"`: the IR version the builder writes (`"1.1"`). The schema's key is `vecdsl-ir`; there is no member
  `irVersion`.
- `"program"`: the `Script` object. Every member is present, unwritten ones as N1 gives them, in schema order, `$type`
  first. Numbers follow N14: an integral number has no fraction (`60.0` is written `60`).
- `"spans": {}` and `"literals": {}`. A builder program has no source text, so it has no positions and no literal texts.
  No synthetic spans are written: a span that points into no text would mislead every tool that maps a diagnostic back.
- No `$norm`. `$norm` is derived by the toolchain's normalizer (N2 to N11); a builder that wrote it would carry
  semantics of its own, and the toolchain recomputes it anyway when it reads the document.

The IR hash (SPEC 2) of a builder program is the IR hash of the text of the same program, because the toolchain
derives `$norm` before hashing. Spans and literals are outside `program`, so they are not part of the hash.

**Text output.** Printing vecDSL text from a builder program is a separate, optional step. The toolchain already prints
text from an IR document (the `text` member of `vecdsl serve`'s `prepare` answer for an IR input, one line); a command
`vecdsl text <document.json>` could expose it formatted. A pure-Python `to_text()` is not part of 0.1.0.

## 7. Unions per host

A union `X.any` is a set of node classes; the IR discriminates them by `$type`. Python: a type alias over the classes
(`QueryMethodAny = BatchQuery | Count | ...`), each class carrying `TAG: ClassVar[Literal["Count"]]`, so `match`
statements and `isinstance` narrow. TypeScript: a discriminated union over `$type`, exhaustive `switch` with a `never`
default. Java: a `sealed interface XAny extends Node`; a record implements every sealed interface whose union admits it
(a node may be in several unions, `VectorSearch` is in `Method.any` and `QueryMethod.any`); permitted subclasses are
inferred within the compilation unit, and a `switch` over a sealed interface without `default` is checked for
exhaustiveness.

## 8. ir2builder

`ir2builder` writes, from an IR document, a formatted module that imports what it uses, binds the `Script` to a module
variable and passes `mypy --strict` (`python -m vecdsl_builder.ir2builder doc.json -o program.py`, or
`vecdsl ir program.vecDSL | vecdsl-ir2builder -`). Style `short` uses the literal and slot short forms where the field
admits every literal; style `nodes` uses layer (a) only. It drops `$norm` and refuses a diagnostics document. It is
generic over the generated tables. Uses: the TCK's round trip, the 28 committed examples
(`builders/python/examples/samples/`), and later the MCP server and the LLM study ("show me this program as builder
code").

## 9. The builder TCK

`builders/tests/` (pytest; the toolchain is `VECDSL_CLI_JAR`):

1. **Generator**: `run.py all --check` up to date; two runs byte-equal; 260 of 260 `$defs`, no gap; no required member
   `null` in a sample.
2. **Round trip** (the evidence for the claim): text, `vecdsl ir` (all samples through `vecdsl ir --export`),
   `ir2builder` in both styles, run the Python, `to_ir(validate=True)`; the program, compared as canonical JSON without
   `$norm`, equals the parsed one; the Python canonical form gives `vecdsl ir --hash` for the parsed IR; and the
   toolchain, given the builder document, gives the same IR hash as the text (asked through `vecdsl serve`, since the
   CLI hashes only a text file). The 29th program, vecdsl-lint's stress text, is not a program (an unresolved
   reference), so it has no IR; its builder form must be refused like the text (section 12).
3. **Examples**: the 28 committed examples equal `ir2builder`'s output and build their samples.
4. **Typing**: mypy --strict is clean on the package, the generator and the examples, and rejects `typing/*.py`
   (wrong enumeration literal, missing required member, a node outside the union, a string where a vector literal is
   expected) with the expected messages on the expected lines; the same programs fail at run time with `BuilderError`.
5. **Prepare equality**: for each sample on its own target, `prepare(text)` and `prepare_ir(builder.to_ir())` in the
   VDBC core give the same IR hash, diagnostics (all but source positions, which refer to the text printed from the
   IR), statements, parameters and provenance; and the toolchain generates the same module, file by file and byte by
   byte, for the text and for the builder document, in Python, TypeScript and Java.
6. **Execute**: `duckdb_demo` built with the builder runs on DuckDB through the duckdb driver with the results of the
   text program, statement by statement.

## 10. TypeScript and Java (proven by the spikes)

`builders/spikes/` holds the generated node layer for five representative `$defs` and the 56 `$defs` they need
(`EMetric`; `Literal.any` with the recursive `ListLit`; `Condition.any`, recursive through `AndCondition`; `Count`,
with a vendor-keyed extension map and a required reference; `diagnostic`, a document-level type with a constant
member), written by the same generator and model as the Python layer (`run.py spikes`). `builders/spikes/check.sh`
compiles them with TypeScript 5.9.3 (`tsc --strict`, ES2022, the VDBC minimum) and `javac --release 21 -Xlint:all
-Werror`, runs a usage program each (including an exhaustive switch over a union), and checks that the four typing
cases are compile errors in both hosts.

**TypeScript** (`@vecdsl/builder`): per node a `readonly` interface that is the IR object
(every key, `$type` the discriminant), an `...Args` interface (required keys required, others optional) and a factory
that fills the N1 defaults; enumerations as string-literal unions with a `const` object of the same name; unions as
discriminated unions; one generated file `nodes.ts` plus `index.ts` (the ergonomic layer, same functions as Python in
camel case: `program`, `lit`, `vector`, `param`, `env`, `ref`, `where`, `eq`, ..., `and`, `or`, `not`), `toIr()` on the
program builder. Numbers: JSON numbers already follow N14 in JavaScript. Runtime checks of section 5 for untyped
callers: one generic checker over a generated table, as in Python.

**Java** (`org.ftn.vecdsl.builder`): records with the IR members as components (`$type` the constant
`TYPE`), compact constructors that reject `null` for required components and make lists and maps immutable and
non-null, `builder(required...)` with setters for the optional members, `toJson()` giving a `LinkedHashMap` in schema
order; enumerations implementing `IrEnum` with `value()`; unions as sealed interfaces. Production layout: one file per
type, package `org.ftn.vecdsl.builder.nodes`, sealed interfaces with explicit `permits` lists (the spike's single
compilation unit infers them). Numbers: `toJson()` MUST write an integral `double` below 10^15 as a `long` (N14); the
spike writes `40.0`, which the toolchain accepts but which is not the canonical form.

Both nights reuse `vecdsl_buildergen.model` (schema plus grammar) and `naming`, add an emitter for the whole schema,
port `ir2builder` (IR to TypeScript or Java source) for their host, and run the same TCK cases (round trip of the 28
samples through `vecdsl serve`, typing cases, prepare equality where a core exists for the host). No decision is open
for them; the open items of section 12 belong to the toolchain and the core.

**Status.** Both packages are generated for all 260 `$defs` (`run.py typescript`, `run.py java`, `all
--check` byte-equal) and pass their builder TCK against `vecdsl serve`: TypeScript (`bash builders/typescript/check.sh`)
and Java (`bash builders/java/check.sh`); `BUILDER_TS_TCK` and `BUILDER_JAVA_TCK` in `ci/expected.env` hold the counts. In each host: the host's canonical
JSON gives the toolchain's IR hash for every sample; the round trip of every sample in both styles, with identity and the
toolchain's IR hash equal, and the stress program refused from both entry points; the committed examples current; the
four typing cases rejected by `tsc --strict` and by javac on the expected lines. Prepare equality with
the VDBC core of the host runs when that core is built.

## 11. Versioning

- A builder writes one IR version, the one it was generated from (`IR_VERSION`, here 1.1), and reads, in `ir2builder`,
  every IR version its schema admits (1.0 and 1.1).
- The builder's minor version follows the IR minor version: `vecdsl-builder` 0.1.x writes IR 1.1, 0.2.x will write
  IR 1.2. A patch release changes neither the IR nor the API (a generator fix, the ergonomic layer, documentation).
  From builder 1.0 on, the builder's major follows vecDSL's major.
- **IR 1.2 additions** (VERSIONING.md: minor changes are additive) appear without breaking a 0.1 program: a new
  optional member is a new optional argument with its N1 default; a new enumeration literal or `VendorId` is a new
  member of the enumeration and of its literal type; a new node class is a new class and a new member of its unions; a
  new `$norm` entry changes nothing, since builders never write `$norm`. A member that becomes required in the grammar
  would reject programs the previous version accepted, so it can only come with a major release.
- **Deprecation**: a construct the grammar marks deprecated (`deprecated` in the metamodel's documentation, or an RFC)
  stays generated and is marked deprecated in each host (`@deprecated` in TypeScript and Java, `warnings.deprecated` /
  `typing_extensions.deprecated` in Python 3.13+) for one minor release before the major release that removes it.

## 12. The three entry points compared

| | text (`.vecDSL`) | embedded string (EMBEDDING.md) | builder |
|---|---|---|---|
| written in | the vecDSL editor, LSP, any editor | a host-language string, marked `language=vecdsl`, a tag or a call | host-language code |
| syntax errors | editor, LSP, `vecdsl check` while typing | vecdsl-lint, the VS Code extension (injected grammar) while typing; the host compiler sees only a string | impossible: no vecDSL syntax |
| wrong enumeration literal, missing required member, wrong node kind | validator at check or prepare | validator at lint or prepare | the host type checker while typing; the runtime at construction |
| unresolved names, validator rules, targets, capability | toolchain at check or prepare | toolchain at lint or prepare | toolchain at prepare (`prepare_ir`), the same diagnostics |
| completion and refactoring | vecDSL LSP | vecDSL LSP inside the string (VS Code) | the host IDE, from the generated types |
| parameters | `$name`, bound at execution | `$name`; a host interpolation is a placeholder and the warning VL001 (EMBEDDING.md section 4) | `param("name")`, bound at execution; host values can be built into literals, never spliced into text |
| cost | a toolchain parse per prepare | the same, plus detection | no parse of the program, but the toolchain still prints and parses it in 0.1, and a builder dependency |
| reads for a human | best | as the text | verbose for large programs; `ir2builder` gives it from text |
| for an LLM | needs the grammar in context | as the text | type-checked output, the schema as the contract |

**What the claim depends on:**

- core: `prepare_ir` attributes a diagnostic to every statement whose line range contains it; the text the
  toolchain prints from an IR document is one line, so without attribution by offset a coverage warning lands on the
  last statement (pinecone_demo and pinecone_full). The core attributes by offset, adds a detached
  `prepare_ir(document, target)`, and maps the toolchain's refusal of an unresolved IR reference to `PrepareError`
  VV001.
- toolchain: the IR reader refuses an unresolved reference with JSON-RPC -32602 before validation, where the
  text gets the linking diagnostic; the reader should keep the name and let linking report it.
- CLI: `vecdsl ir --hash <document.json>` and `vecdsl text <document.json>`.
