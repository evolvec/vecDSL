# Architecture

vecDSL is a language with one toolchain and three host runtimes. A program is parsed and checked once, mapped to a
target once, and rendered as Python, TypeScript or Java. This page names the components, what each may depend on, and
where new shared code belongs. The design decisions with their alternatives are in
[vdbc/DECISIONS.md](vdbc/DECISIONS.md); the folders are listed in [docs/development.md](docs/development.md#repository-layout).

## Overview

```
 program text      host code with a program in it      typed builder
      |                          |                          |
      +------------+-------------+--------------------------+
                   v
   org.ftn.vecDSL: grammar -> model -> validator -> IR
                   |
                   v
   generator/<vendor>: mapping -> Code (one program model) -> printer per host
                   |
      +------------+----------------------------+
      v                                         v
 generated project                      vecdsl serve (JSON-RPC)
 (vecdsl gen, Eclipse)                          |
                                                v
                              VDBC core of the host: prepare, bind, plan
                                                |  SPI
                                                v
                              VDBC driver of the vendor -> vendor SDK -> server
```

The same generated code runs on both paths. A generated project is a program of its own; the VDBC core loads the
generated module of a prepared program and hands its statements to a driver.

## Components

| component | is responsible for | may use |
|---|---|---|
| `org.ftn.vecDSL` | the grammar, the metamodel, the validator, the formatter, the IR (`ir/`), the coverage index (`coverage/`), the editor services every host shares (`editor/`) and the generators (`generator/`) | Xtext and EMF; no editor, no command line, no vendor SDK |
| `org.ftn.vecDSL.ide` | content assist, hover, quick fixes and formatting without a user interface | `org.ftn.vecDSL` |
| `org.ftn.vecDSL.ui` | the Eclipse editor | `org.ftn.vecDSL`, `org.ftn.vecDSL.ide`, Eclipse |
| `vecdsl-cli` | the command line and the server process `vecdsl serve` ([PROTOCOL.md](vecdsl-cli/PROTOCOL.md)) in one jar | the sources of `org.ftn.vecDSL` |
| `vecdsl-lsp` | the language server in one jar | the sources of `org.ftn.vecDSL` and `org.ftn.vecDSL.ide` |
| `vscode-vecdsl` | the Visual Studio Code extension | the jar of `vecdsl-lsp`, through the protocol |
| `vdbc/` | the driver API: the specification ([SPEC.md](vdbc/SPEC.md)), the decisions and the API and SPI declarations of the three hosts (`api/`) | nothing |
| `vdbc-python/core`, `vdbc-typescript/core`, `vdbc-java/core` | preparing, binding, planning, results, provenance and diagnostics, for every target | the toolchain through `vecdsl serve` (Java: the jar on the class path); no vendor SDK |
| `vdbc-<host>/drivers/<vendor>` | opening a connection, running a plan, reading the vendor's answer, translating the vendor's errors | the SPI of its core, the generated runtime it ships, one vendor SDK |
| `vdbc-tck` | the checks and recorded results every host is tested with | the hosts through an adapter process ([ADAPTER.md](vdbc-tck/ADAPTER.md)) |
| `builders/` | writing a program as typed host code | the IR schema |
| `vecdsl-lint`, `vdbc-typescript/tag`, `vdbc-java/embedded` | programs embedded in host code | the toolchain, the core of the host |
| `vecdsl-mcp` | an MCP server over the toolchain and the drivers | the Python core |
| `coverage-site` | the Capability Matrix | the coverage index |

Two rules hold everywhere. A file that a tool writes is never edited by hand ("Sources and copies"), and a vendor's
knowledge lives in the vendor's own folders: `generator/<vendor>/` and `drivers/<vendor>/`.

## The generator

`generator/VecDSLGenerator.xtend` calls one `TargetGenerator` per target. Each generator has the same parts:

| part | file | knows |
|---|---|---|
| mapping | `<Vendor>Statements.xtend`, `<Vendor>Schema.xtend`, `<Vendor>Filter.xtend` | the vendor's concepts: which call realizes a construct, and which construct has none |
| program model | `generator/code/Code.java`, `Program.java` | nothing of a vendor or a host: operations, arguments and expressions |
| printers | `<Vendor>Python.java`, `<Vendor>TypeScript.java`, `<Vendor>Java.java` | how one host and one SDK write an operation |
| runtime | `python/`, `typescript/`, `java/` | what is composed at run time: conversions of scores, waits for visibility, result shapes |
| facts | `<vendor>.properties`, `COVERAGE.md`, `MAPPING.md`, `environment/` | versions, the status of every construct, the evidence and the local server |

The mapping runs once per statement, so a semantic decision is made once and the three hosts agree. A printer decides
syntax only. A construct the target cannot realize raises `Unsupported` with the reason; it never becomes code that
behaves differently.

## Boundaries of the drivers and cores

`python tools/architecture/check.py` enforces these rules on every pull request
([tools/architecture/README.md](tools/architecture/README.md) lists them all with their section of the specification):

- A driver imports the SPI of its core and nothing else of vecDSL: not the toolchain, not the parser or the validator,
  no internal module of a core (`ARCH-IMPORT`, `ARCH-MANIFEST`, `ARCH-PROCESS`).
- A driver runs the plan it is given. It reads only the fields of a `StatementPlan`, calls `plan.compiled`, and
  exposes no API beyond the SPI (`ARCH-PLAN`, `ARCH-COMPILED`, `ARCH-SPI`).
- A driver does not retry, pool, cache, sleep or log (`ARCH-RETRY`, `ARCH-POOL`, `ARCH-CACHE`, `ARCH-SLEEP`,
  `ARCH-LOG`), makes no write visible itself (`ARCH-VISIBILITY`), and has no option that holds a secret
  (`ARCH-SECRET`).
- The runtime a driver ships is the generated one, byte for byte (`ARCH-RUNTIME-SYNC`).
- A core has no code for a single vendor: every place where a core names a vendor is justified in
  `tools/architecture/core-vendors.json`.
- A driver stays thin. `tools/architecture/budget.json` holds the hand-written lines and the complexity each driver
  may reach. A permitted exception to a rule is an entry of `exceptions.json` with its reason.

## Sources and copies

These files are written by a tool. Change the source, run the tool, commit both. A CI job compares them.

| copy | source | tool |
|---|---|---|
| `org.ftn.vecDSL*/src-gen/`, `model/generated/` | `VecDSL.xtext` | `GenerateVecDSL.mwe2` in Eclipse |
| `org.ftn.vecDSL/xtend-gen/` | the `.xtend` files | the Eclipse builder |
| `coverage/index/<vendor>.json` | `generator/<vendor>/COVERAGE.md` | `org.ftn.vecDSL/tools/coverage_index.py` |
| the coverage index in the three cores | `coverage/index/` | `vdbc-python/core/tools/sync_index.py --write`, `vdbc-typescript/tools/sync_index.mjs --write`; for Java a copy of the files with a new `SHA256SUMS` |
| the runtime in each driver | `generator/<vendor>/<host>/`, `generator/common/shapes/` | `sync_runtime` in `vdbc-<host>/drivers/tools/` with `--write` |
| `spec/GRAMMAR.md`, `METAMODEL.md`, `KEYWORDS.txt`, `ir/` | the grammar and the metamodel | `spec/tools/` |
| the node classes of `builders/` | the IR schema | `builders/generator/run.py all` |
| the resources of `vecdsl-mcp` | `spec/` | `vecdsl-mcp/tools/sync_resources.py --write` |
| the syntax of `vscode-vecdsl` | `VecDSL.xtext` | `npm run grammar` |
| `vdbc-tck/expected/` | the toolchain, and runs against each server | `vdbc-tck/tools/record_expected.py`, `record_results.py` |

## Where new shared code belongs

Code that two vendors need is written once, in the first of these places that fits:

| what the code does | where |
|---|---|
| decides how a construct maps, for several targets | `generator/common/` (examples: `FieldLimits`, `ShapeSpec`) |
| represents or renders a literal, an expression or a call | `generator/code/` for the model, `generator/common/` for a host's syntax (example: `Py`) |
| runs in the generated program on several targets | a module under `generator/common/`, with one implementation per host and one shared file of test cases (example: `shapes/`) |
| is the same in the drivers of one host | the SPI toolkit of that host's core: `vecdsl._driver` in Python, `@vecdsl/driver` in TypeScript, `org.ftn.vecdsl.vdbc.spi` in Java |
| is the same in the TCK adapters of several hosts | `vdbc-tck/tcklib/`, when it can run in the runner |

Some code does not follow this yet. A contribution that moves one of these to its place is welcome:

- The Java drivers each have their own `Versions` (the installed SDK version and its range), `Raw.adapt` and
  `Adopt.call`; the TypeScript drivers have `installedVersion` and the range test. They belong in the SPI toolkit.
- The printers of one host share the methods that render an expression, a call and the main program (`expr`, `call`,
  `run`, `main`). They belong in one printer base per host under `generator/common/`. The generated files must not
  change.
- Every runtime rounds a score itself (`roundHalfEven`) and every Java runtime reads its arguments itself
  (`parameters`, `parseArguments`). They belong in a module like `shapes/`. This changes the generated projects, so
  the runtime copies and the counts of files per sample change with it.

When a helper moves into a core, lower the budgets of the drivers it leaves in the same pull request.
