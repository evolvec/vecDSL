# Building and testing vecDSL

How to build every part of the repository from a clone, run its tests and check the result.
[CONTRIBUTING.md](../CONTRIBUTING.md) says which rules a change follows and how to open a pull request, and
[ARCHITECTURE.md](../ARCHITECTURE.md) how the parts fit together. To use vecDSL you need none of this:
[install.md](install.md).

The shortest way to a working toolchain, with JDK 21, Maven 3.9 and Python 3.11 (all or later), on Windows in Git Bash:

```bash
git clone https://github.com/EvolVEC/vecDSL.git && cd vecDSL
bash ci/run_all.sh build-cli                 # vecdsl-cli/target/vecdsl-cli.jar, with its tests
bash vecdsl-cli/bin/vecdsl.sh check org.ftn.vecDSL.tests/samples
```

## Repository layout

| path | contents |
|---|---|
| `org.ftn.vecDSL/` | the runtime bundle: grammar `src/org/ftn/vecDSL/VecDSL.xtext`, generated metamodel `model/generated/`, validator, formatter, IR (`ir/`), coverage index (`coverage/`), editor services shared by every host (`editor/`), the generators (`generator/`) and the capability manifests (`capabilities/`) |
| `org.ftn.vecDSL/src/org/ftn/vecDSL/generator/<vendor>/` | one generator per target: the Xtend and Java code, the runtimes and templates (`python/`, `typescript/`, `java/`), the local environment (`environment/`, with its `README.md`), `COVERAGE.md` and `MAPPING.md` |
| `org.ftn.vecDSL/src/org/ftn/vecDSL/generator/common/shapes/` | the shared result-shape module (boost, cursor, mmr, group-by, sort, totals, aggregations) in Python, TypeScript and Java, with its `README.md` |
| `org.ftn.vecDSL/tools/` | `coverage_index.py` (builds the coverage index from the `COVERAGE.md` files) and `grammar_report.py` (grammar exports) |
| `org.ftn.vecDSL.ide/` | editor services for language servers (content assist, hover, quick fixes, formatting) |
| `org.ftn.vecDSL.ui/` | the Eclipse editor |
| `org.ftn.vecDSL.tests/` | the JUnit 5 tests; `samples/` holds the sample programs (a demo and a full sample per target, and `redis_coverage`) as a project of its own; `scenarios/` holds scenario programs and `scenarios/negative/` programs that each violate one well-formedness judgment |
| `org.ftn.vecDSL.ui.tests/` | the editor tests (JUnit Plug-in Test) |
| `spec/` | the language specification of vecDSL 2.0 (specification versions 1.0 and 1.1): `VecDSL-1.0.xtext`, `VecDSL-1.1.xtext`, `GRAMMAR.md`, `SEMANTICS.md`, `TARGET-DEFINED.md` (the points each target decides), `METAMODEL.md`, `KEYWORDS.txt`, `VERSIONING.md`, `CHANGELOG.md`, `README.md` (what the specification is and how to check it), the IR schema (`ir/`), the grammar exports (`csv/`), eight rejected programs (`negative/`), the conformance corpus (`conformance/`) and the scripts that build these files (`tools/`) |
| `vecdsl-cli/` | the command-line toolchain: `vecdsl check`, `fmt`, `ir`, `gen`, `explain`, `coverage`, `version` in one runnable jar (Maven) |
| `vecdsl-lsp/` | the language server: Xtext's language server with the editor services of `org.ftn.vecDSL.ide` and the preview request `vecdsl/generate` (Maven) |
| `vscode-vecdsl/` | the Visual Studio Code extension: highlighting, the language server as client, a generated-code preview (npm) |
| `vecdsl-mcp/` | the vecDSL MCP server: the tools `vecdsl_validate`, `vecdsl_explain`, `vecdsl_capabilities`, `vecdsl_generate` and `vecdsl_execute` over the Python core of VDBC, with the specification, the coverage matrices and the samples as resources (Python, official MCP SDK) |
| `vecdsl-lint/` | the linter for vecDSL programs embedded in Python, TypeScript and Java source files (Python) |
| `builders/` | typed builders that write a vecDSL program from host-language code, in Python, TypeScript and Java |
| `vdbc/` | VDBC, the driver API: specification, decision record, API declarations per host and examples |
| `vdbc-python/`, `vdbc-typescript/`, `vdbc-java/` | the VDBC core and the fourteen vendor drivers of each host, and the packaged toolchain for Python and npm |
| `vdbc-tck/` | the TCK, the compatibility tests of the driver API: the checks, the recorded results and the runner every host is tested with |
| `coverage-site/` | the Capability Matrix: `tools/build_site.py` writes a static site from the coverage index into `coverage-site/site/`, and the workflow `pages.yml` publishes it |
| `ci/`, `.github/workflows/ci.yml` | continuous integration: one script per job, the same on GitHub Actions and on a developer machine, and the expected numbers (`ci/expected.env`) |
| `docs/` | the guides ([README.md](README.md) lists them), the development process (`docs/internals/process.md`) and the release notes (`docs/releases/`) |
| `.github/` | the workflows, the repository checks and the pre-push hook (`governance/`), the templates of issues and pull requests |
| `tools/architecture/` | the architecture check of the drivers and cores |

`src-gen/` and `xtend-gen/` are committed, so the projects build without running the Xtext generator.

## Requirements

- Eclipse IDE, Eclipse Modeling Tools package, with Xtext 2.42 (Help > Install New Software, the Xtext update site)
- Java 21 (the bundles require JavaSE-21)
- Python 3.10 or later for the scripts in `org.ftn.vecDSL/tools/`, `spec/tools/`, `coverage-site/tools/` and `ci/`
  (standard library only, except `spec/tools/ir_schema.py --check`, which needs `jsonschema`)
- For the toolchain and the tests without Eclipse: Maven 3.9 or later with access to Maven Central
- For the extension: Node.js 22.13 or later with npm
- For the Python packages and the linters: Python 3.11 or later
- To run generated code or a driver against a server: Docker ([generated-code.md](generated-code.md))

## Import into Eclipse

1. Clone the repository and open an Eclipse workspace (the clone itself can be the workspace folder).
2. File > Import > General > Existing Projects into Workspace, select the clone, tick "Search for nested projects", and
   import the six projects: `org.ftn.vecDSL`, `org.ftn.vecDSL.ide`, `org.ftn.vecDSL.ui`, `org.ftn.vecDSL.tests`,
   `org.ftn.vecDSL.ui.tests` and `samples` (the sample programs inside `org.ftn.vecDSL.tests`). The folders of the
   other components are not Eclipse projects and are not imported.
3. Project > Clean, all projects. The workspace builds without errors.

Regenerating the language infrastructure (`org.ftn.vecDSL/src/org/ftn/vecDSL/GenerateVecDSL.mwe2`, Run As > MWE2 Workflow)
is needed only after a grammar change. On its first run Xtext downloads the ANTLR generator jar
(`.antlr-generator-3.2.0-patch.jar`), which is not committed.

## Run the tests

- `org.ftn.vecDSL.tests`: Run As > JUnit Test (JUnit 5). The number of tests is
  `CORE_TESTS` in `ci/expected.env`.
- `org.ftn.vecDSL.ui.tests`: Run As > JUnit Plug-in Test, not plain JUnit Test, because the editor tests need a
  workbench. [TROUBLESHOOTING.md](troubleshooting.md) has the launch settings.

`ScenarioProgramsTest` and `NegativeProgramsTest` read `org.ftn.vecDSL.tests/scenarios` and `scenarios/negative` and write
`scenario-results.csv` and `negative-results.csv` next to the programs; the system properties `vecdsl.scenarios` and
`vecdsl.negative` point them to other folders. Several generator tests write generated code under
`org.ftn.vecDSL.tests/generated/`. Neither output is committed.

## Run the tests without Eclipse

`ci/tests/pom.xml` builds `org.ftn.vecDSL`, `org.ftn.vecDSL.ide` and `org.ftn.vecDSL.tests` with Maven and runs the
same tests with surefire, from the folder of the test project. It needs Java 21 or later, Maven 3.9 or later and
access to Maven Central (Xtext 2.42.0 and its dependencies). From the repository root:

```
mvn -f ci/tests/pom.xml clean test
```

Expected: a surefire summary with `CORE_TESTS` (`ci/expected.env`) runs and no failure, error or skip, and
`BUILD SUCCESS`; the reports are in `ci/tests/target/surefire-reports`, and
`python ci/junit_counts.py ci/tests/target/surefire-reports` prints the runs per class. Like the Eclipse run, it
writes `org.ftn.vecDSL.tests/generated/`. `org.ftn.vecDSL.ui.tests` needs the Eclipse workbench and runs only in
Eclipse.

## Verify your setup

After a clone, these are the results to expect:

| check | how | expected |
|---|---|---|
| Eclipse build | Project > Clean, all projects | 0 errors |
| core tests | `org.ftn.vecDSL.tests`, Run As > JUnit Test, or `mvn -f ci/tests/pom.xml clean test` | `CORE_TESTS` runs, 0 failures |
| editor tests | `org.ftn.vecDSL.ui.tests`, Run As > JUnit Plug-in Test | 0 failures |
| coverage index | `python org.ftn.vecDSL/tools/coverage_index.py --check` | 14 lines "up to date", exit 0 |
| vecdsl-cli on the samples | `vecdsl-cli/bin/vecdsl.sh check org.ftn.vecDSL.tests/samples` (Windows: `vecdsl-cli\bin\vecdsl.cmd`), after building vecdsl-cli | last line `CHECK_SUMMARY` of `ci/expected.env`, exit 0 |
| everything CI runs | `bash ci/run_all.sh` (Git Bash on Windows) | every job with `exit 0`, last line `run_all.sh: all checks passed`; extension-integration runs only with `CI_INTEGRATION=1` |

`ci/README.md` lists what each CI job checks and `ci/expected.env` every expected number. When a result differs,
[TROUBLESHOOTING.md](troubleshooting.md) lists the known problems and their fixes.

## Coverage matrices

For each target, `org.ftn.vecDSL/src/org/ftn/vecDSL/generator/<vendor>/` holds:

- `COVERAGE.md`: one row for each of the 456 constructs of the metamodel, with its status (native, concealed,
  unsupported, not-applicable), the Python, TypeScript and Java calls, the reference to the target's documentation or
  source, the test that covers it, and notes. Every native or concealed row is generated; a value of it that vecDSL 2.0
  does not generate is marked "not generated in 2.0" in the notes, with a way out, and the generator refuses it.
- `MAPPING.md`: the facts behind the mapping, numbered, each with its source, then the findings from runs against the
  target's server ("Server findings") and the known limitations.

A `COVERAGE.md` whose header carries a `Tier:` line assigns the target's tier: Tier 1 targets run their generated code
in CI against a local instance, Tier 2 targets at release time.

The editor, the language server and the command-line checker read the coverage index
`org.ftn.vecDSL/src/org/ftn/vecDSL/coverage/index/<vendor>.json`, which is built from the `COVERAGE.md` files. After a
change to a `COVERAGE.md`, from the repository root:

```
python org.ftn.vecDSL/tools/coverage_index.py          # writes the 14 index files
python org.ftn.vecDSL/tools/coverage_index.py --check  # exit 1 if an index differs from its COVERAGE.md
```

then refresh `org.ftn.vecDSL` in Eclipse (F5). `CoverageIndexTest` fails while an index is out of date. The Capability
Matrix shows all 14 matrices side by side: `python coverage-site/tools/build_site.py` writes it into
`coverage-site/site/`; `coverage-site/README.md` describes the site and how to look at it.

## Build the other components

Each component is a folder of this repository. Its builds read the bundles of the repository as sources
(`../org.ftn.vecDSL`, `../org.ftn.vecDSL.ide`), so build them from a clone with the folder layout unchanged.

| component | build | documentation |
|---|---|---|
| `vecdsl-cli/` | `mvn -q clean package` in `vecdsl-cli/`: the tests, then `vecdsl-cli/target/vecdsl-cli.jar`; run it with `bin/vecdsl.sh`, `bin\vecdsl.cmd` or `bin\vecdsl.ps1` | `README.md` (commands), `BUILD.md` |
| `vecdsl-lsp/` | `mvn -q clean package` in `vecdsl-lsp/`: the tests, then `vecdsl-lsp/target/vecdsl-lsp.jar` | `README.md` (protocol, editors), `BUILD.md` |
| `vscode-vecdsl/` | `npm ci`, `npm run check-grammar`, `npm run compile`, `npm run lint`, `npm test`, `npm run check-notices` in `vscode-vecdsl/`; `npx @vscode/vsce package` writes the `.vsix`, with the jar of vecdsl-lsp | `README.md` (installation, settings), `BUILD.md`, `CHANGELOG.md` |
| `vecdsl-mcp/` | `pip install -e vdbc-python/core -e vdbc-python/drivers/duckdb -e vecdsl-mcp[dev]`, then `pytest vecdsl-mcp/tests` or `bash ci/mcp.sh` | `README.md` (configuration of MCP clients, tools, safety model) |
| `vecdsl-lint/` | `pip install -e vecdsl-lint[test]`, then `pytest vecdsl-lint` or `bash ci/lint.sh` | `README.md`, `EMBEDDING.md` |
| `builders/` | one folder per host, each with its own build; `bash ci/builders.sh` | `README.md` of each host, `vdbc/BUILDERS.md` |
| `vdbc-python/` | `pip install -e vdbc-python/core -e vdbc-python/drivers/<vendor>`; `bash ci/packaging.sh` builds the wheels, with the toolchain's | `core/README.md`, `drivers/<vendor>/README.md`, `toolchain/README.md` |
| `vdbc-typescript/` | `npm ci` and `npm run build` in `core/`, then in `drivers/<vendor>/` | `README.md`, `drivers/<vendor>/README.md` |
| `vdbc-java/` | `bash vdbc-java/core/check.sh`, `bash vdbc-java/drivers/check.sh <vendor>` | `README.md`, `drivers/README.md` |
| `vdbc-tck/` | `python vdbc-tck/run_tck.py --host python --level core` and the options of its README | `README.md`, `ADAPTER.md`, `TROUBLESHOOTING.md` |
| `coverage-site/` | `python coverage-site/tools/build_site.py`, then `--check`; `coverage-site/tools/check_agreement.py -- java -jar vecdsl-cli/target/vecdsl-cli.jar` compares it with the CLI | `README.md` |
| `ci/` | `bash ci/run_all.sh` from the repository root, or one job: `bash ci/<job>.sh` | `README.md`, `expected.env` |
