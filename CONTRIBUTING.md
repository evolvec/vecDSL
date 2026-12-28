# Contributing to vecDSL

Thank you for your interest. This guide takes you from a fresh clone to a pull request: how to build and test each
part, which rules the code follows, and how to add a construct or an engine. [ARCHITECTURE.md](ARCHITECTURE.md)
explains how the parts fit together and is the better first read for a larger change.

## Before you start

- Open an issue for anything larger than a fix, so the change can be agreed before you write it.
- Contributions are accepted under the [Apache License 2.0](LICENSE), the license of the repository (its section 5).
- Security problems are reported privately, not in an issue: see [SECURITY.md](SECURITY.md).

## Set up

You need Git, a JDK 21 or later, Maven 3.9 or later, Python 3.11 or later and Node.js 22.13 or later with npm. Docker
is needed only for the engines that run as a server. On Windows run every command below in Git Bash
([docs/internals/platforms.md](docs/internals/platforms.md) states what the scripts promise there).

Most changes need the toolchain jar first:

```bash
bash ci/run_all.sh build-cli       # tests vecdsl-cli and writes vecdsl-cli/target/vecdsl-cli.jar
```

`ci/run_all.sh` runs the jobs of the CI by name, on your machine as on GitHub. The log of a job is
`ci/.work/<job>.log`. [ci/README.md](ci/README.md) says what each job needs and checks.

## Build and test a part

| you change | build and test with | jobs to run before the pull request |
|---|---|---|
| the grammar, validator, IR, a generator | Eclipse or Maven, below | `build-cli tests samples` |
| `vecdsl-cli`, `vecdsl-lsp` | `mvn -q clean package` in the folder | `build-cli`, `build-lsp` |
| the VS Code extension | `npm ci && npm test` in `vscode-vecdsl/` | `build-extension` |
| the Python core or a driver | below | `drivers` |
| the TypeScript core or a driver | below | `typescript-core typescript-drivers` |
| the Java core or a driver | below | `java-core java-drivers` |
| the builders | `builders/README.md` | `builders` |
| `vecdsl-lint`, `vecdsl-mcp` | `pytest` in the folder, after `pip install -e` | `lint`, `mcp` |
| a coverage matrix | `python org.ftn.vecDSL/tools/coverage_index.py` | `coverage-index` |
| a script, a workflow | the script itself | `ruff shellcheck workflow-check` and `python ci/lint_scripts.py` |

`bash ci/run_all.sh` without a name runs everything and takes hours; the pull request runs the same jobs in parallel.

**The language and the generators.** In Eclipse (Modeling Tools with Xtext 2.42) import the six projects as
[docs/development.md](docs/development.md#import-into-eclipse) describes, and run `org.ftn.vecDSL.tests` as a JUnit test. After a
change of `VecDSL.xtext` run `GenerateVecDSL.mwe2`, then Project > Clean. Without Eclipse:

```bash
mvn -f ci/tests/pom.xml clean test
```

Maven compiles the committed `xtend-gen/`. It does not translate a changed `.xtend` file: Eclipse does, and the result
is committed with the source.

**Python.**

```bash
python -m venv .venv && source .venv/bin/activate       # Windows: source .venv/Scripts/activate
pip install -e "vdbc-python/core[dev]" -e vdbc-python/drivers/duckdb
export VECDSL_CLI_JAR="$PWD/vecdsl-cli/target/vecdsl-cli.jar"
pytest vdbc-python/core/tests
pytest vdbc-python/drivers/duckdb/tests
mypy --strict vdbc-python/core/src
```

**TypeScript.** The core is built first; a driver depends on its folder.

```bash
export VECDSL_CLI_JAR="$PWD/vecdsl-cli/target/vecdsl-cli.jar"
(cd vdbc-typescript/core && npm ci && npm test)
(cd vdbc-typescript/drivers/duckdb && npm ci && npm test)
```

**Java.** The packages are built with `javac` through their `check.sh`, not with Maven; the script names the jars it
needs. The job `java-drivers` fetches the SDK jars of the embedded engines once, into `vdbc-java/drivers/target/jars`.

```bash
bash vdbc-java/core/check.sh
bash ci/run_all.sh tests java-drivers       # the first time: the generated projects, the SDK jars, then the checks
bash vdbc-java/drivers/check.sh duckdb      # afterwards, one driver
```

## Run the TCK

The TCK ([vdbc-tck/README.md](vdbc-tck/README.md)) runs the same checks against each host and compares the answers
with recorded results. Level `core` needs no engine:

```bash
python vdbc-tck/run_tck.py --host python --adapter "python vdbc-tck/tools/python_adapter.py" --level core
```

The adapters of the other hosts are `node vdbc-typescript/tck/adapter.mjs` and `bash vdbc-java/tck/adapter.sh`, with
the driver's name after it for Java.

**Embedded engines** (DuckDB, LanceDB) need nothing but the driver:

```bash
python vdbc-tck/run_tck.py --host python --adapter "python vdbc-tck/tools/python_adapter.py" \
  --level execute --target duckdb --url vecdsl:duckdb::memory:
```

**Server engines** run in the container the generator describes. Generate a sample of the engine and start its compose
file; the comment at the top of the file names the ports, the variables for credentials and the time to wait.

```bash
bash vecdsl-cli/bin/vecdsl.sh gen org.ftn.vecDSL.tests/samples/qdrant_demo.vecDSL --target qdrant --lang all -o out
export VECDSL_QDRANT_API_KEY=vecdsl-local-key
docker compose -f out/qdrant/docker-compose.yml up -d --wait
pip install -e vdbc-python/drivers/qdrant
python vdbc-tck/run_tck.py --host python --adapter "python vdbc-tck/tools/python_adapter.py" \
  --level execute --target qdrant --url vecdsl:qdrant:http://localhost:6333
docker compose -f out/qdrant/docker-compose.yml down -v
```

Its README lists the URL of every engine. Use a server of your own that holds nothing else, run one engine at a time,
and start each run on an empty volume. The expected counts per engine and host are in `ci/expected.env`.

## Coding standards

The linters decide; a review does not repeat them.

| language | standard | checked by |
|---|---|---|
| every file | UTF-8, LF line ends (`.gitattributes` names the exceptions), no path longer than 150 characters | `python ci/lint_scripts.py` |
| Python | the rules of `ruff.toml`; full type annotations | `bash ci/ruff.sh`; `mypy --strict` in the jobs of each package |
| TypeScript | `strict` compiler options, ES modules; ESLint `strictTypeChecked` in `vscode-vecdsl` | `tsc` in every build; `npm run lint` |
| Java | release 21, no compiler warning in `vdbc-java` (`-Xlint:all -Werror`); tabs | every `check.sh` |
| Xtend, the bundles | tabs; Xtext's conventions for the language infrastructure | the Eclipse build, 0 errors |
| shell | `source ci/lib.sh` in a CI script, `set -euo pipefail` elsewhere; the platform rules of `docs/internals/platforms.md` | `bash ci/shellcheck.sh`; `python ci/lint_scripts.py` |
| drivers and cores | the boundaries and the size budget of [ARCHITECTURE.md](ARCHITECTURE.md) | `python tools/architecture/check.py` |

Rules that no linter checks:

- Keep lines to 120 characters. Tables and URLs may be longer.
- A comment states a reason the code cannot show: a vendor's behaviour with its version, an invariant, a section of
  the specification. It does not repeat the code or tell its history.
- An error is handled where something can be done about it. A broad `catch` or `except` says in a comment why.
- A function does one step. Split one that passes 80 lines.
- Look for the shared place before you copy a function (ARCHITECTURE.md, "Where new shared code belongs").
- A count that a script produces is not written into a document. Name the variable of `ci/expected.env` instead.

**Baselines.** ruff and shellcheck fail only on new findings; the known ones are in `ci/ruff_baseline.jsonl` and
`ci/shellcheck_baseline.jsonl`. When you fix one, remove its entry with `python ci/lint_baseline.py ruff --prune`. Do
not add an entry: fix the finding, or silence it on its line with the reason (`# noqa: BLE001 - reason`,
`# shellcheck disable=SC2086  # reason`).

## Add a construct to the language

A new clause or statement changes the specification, so it starts with a proposal
([spec/VERSIONING.md](spec/VERSIONING.md), "The RFC process"). Once it is accepted:

1. Change `VecDSL.xtext`, run `GenerateVecDSL.mwe2`, and copy the grammar to `spec/`. An additive change keeps the
   namespace URI.
2. Add its well-formedness rules to `VecDSLValidator.java`, with one test per rule and a rejected program under
   `org.ftn.vecDSL.tests/scenarios/negative/`.
3. Extend `ir/` (`IrWriter`, `IrReader`, `IrNormalizer`), the schema (`spec/tools/ir_schema.py`) and, if a default or
   a normal form is involved, a rule in [spec/SEMANTICS.md](spec/SEMANTICS.md). A point you leave to the target goes
   into [spec/TARGET-DEFINED.md](spec/TARGET-DEFINED.md).
4. Rebuild the generated documents and copies (ARCHITECTURE.md, "Sources and copies"): `spec/`, the builders, the VS
   Code syntax, the MCP resources.
5. Add a row to the `COVERAGE.md` of every target, with the reference that proves its status.
   `python org.ftn.vecDSL/tools/<vendor>_coverage.py --check` finds a missing row. Rebuild the coverage index and its
   copies.
6. Map it in the generators. On a target that cannot realize it, raise `Unsupported` with the reason and the way out.
7. Use it in a sample or a coverage test, record the expected values (`vdbc-tck/tools/record_expected.py`), and add a
   line to `spec/CHANGELOG.md`.

## Add an engine

An engine is a generator, a coverage matrix, three drivers and its entries in the TCK. Take the closest existing
engine as the model: DuckDB for an embedded library, pgvector for SQL, Qdrant for an API with typed requests,
Elasticsearch for JSON over HTTP. The parts can come in several pull requests, in this order.

1. **The vendor id.** Add it to `VendorId` in `VecDSL.xtext`. This is a minor version of the specification (see
   above). Register the id in `VecDSLOutputConfigurationProvider.VENDORS`, `VecDSLGenerator.xtend`, `VENDORS` and
   `GEN_FILES_PER_SAMPLE` of `ci/expected.env`, `tools/architecture/archcheck/model.py` and
   `vdbc-tck/tcklib/volatility.py`.
2. **The facts.** Create `generator/<vendor>/<vendor>.properties` with the pinned server and SDK versions, and
   `MAPPING.md` with what you found out about the engine, each fact with its source and version.
3. **The coverage matrix.** Write `COVERAGE.md`, one row per construct with a status, the calls and a reference, and
   `org.ftn.vecDSL/tools/<vendor>_coverage.py` on the shared checker in `tools/coverage/`. Build the index
   (`coverage_index.py`) and copy it into the three cores.
4. **The generator.** Write the mapping (`<Vendor>Statements`, `<Vendor>Schema`, `<Vendor>Filter`), the three printers
   and the three runtimes. Use `generator/common/shapes/` for the result clauses the engine lacks. Scores are
   converted to the canonical similarity of SEMANTICS.md, N2. For a server add `environment/docker-compose.yml` with a
   pinned image and a health check.
5. **The tests of the generator.** Add a demo and a full sample to `org.ftn.vecDSL.tests/samples/`, a
   `<Vendor>GeneratorTest` and a `<Vendor>CoverageTest` that names the constructs it exercises.
6. **The drivers.** Create `vdbc-<host>/drivers/<vendor>/` for Python, TypeScript and Java with the SPI of
   [vdbc/SPEC.md](vdbc/SPEC.md), section 9. Copy the runtime with `sync_runtime`. The package names are
   `vecdsl-driver-<vendor>` (PyPI and Maven, group `io.github.evolvec.vecdsl`) and `@vecdsl/driver-<vendor>` (npm).
   `tools/architecture/check.py` holds a new driver to the ceilings of its host.
7. **The TCK.** Teach `vdbc-tck/tcklib/servers.py` to list and remove the engine's objects between cases, add the
   vendor parts to the three adapters, and record the results of the samples with `vdbc-tck/tools/record_results.py`.
   The three hosts must agree with the recording.
8. **The CI.** Add the driver to the jobs of its host. An engine whose container starts quickly runs on every pull
   request (Tier 1); the others run before a release (Tier 2). The `Tier:` line of `COVERAGE.md` says which.

## Open a pull request

- Branch from an up-to-date `main`; `main` changes through pull requests only and keeps a linear history, so rebase
  and do not merge.
- A commit message is one line that says what changes, in the imperative
  (`Refuse a zero vector under cosine on Redis`). One commit holds one change with its tests.
- Every change of behaviour comes with a test that fails before it and passes after it.
- A changed number of `ci/expected.env` is the number the script printed, and the pull request says why it moved. A
  lower number of tests needs a reason.
- Generated files are committed with their source, never edited alone.
- A new file or folder at the top level needs its own `!/` line in `.gitignore`, which is an allowlist.
- Fill in the template: what and why, the commands you ran with their result, and the review gate when a gated path
  changes.

**How a change is checked.** Every job of the workflows is a required check. The first ones answer within minutes:
`coverage-index`, `count-audit`, `workflow-check`, `tck-secrets`, `ruff`, `shellcheck`, `lint-scripts`, `architecture`
and `governance`. The builds, the drivers and the TCK follow, on Linux and Windows.

**Review.** The maintainer reviews every pull request ([.github/CODEOWNERS](.github/CODEOWNERS)). A change of a
contract (the specification, the SPI, the grammar, the IR, a generator, the toolchain protocol, the expected results)
passes the review gate of [docs/internals/process.md](docs/internals/process.md), section 2, and is recorded in
[vdbc/DECISIONS.md](vdbc/DECISIONS.md) when it settles a question. Releases are described in
[releasing](docs/internals/releasing.md).
