# Installing vecDSL

| you want to | go to |
|---|---|
| write `.vecDSL` files in Visual Studio Code or Eclipse and generate projects | [editors.md](editors.md) |
| run vecDSL from a Python, TypeScript or Java application | this page: [Python](#python), [TypeScript](#typescript), [Java](#java) |
| check and generate on the command line | [Command line](#command-line) |

The [README](../README.md) installs what a first run on DuckDB needs. This page has the other engines and systems, and
what to do when a step fails.

## Python

Python 3.11 or later, 64 bit. Three packages make a working installation:

| package | what it is |
|---|---|
| `vecdsl` | the core: prepares programs, checks them for an engine, binds values, returns results |
| `vecdsl-driver-<id>` | runs prepared programs on one engine, with its client library. The extra `vecdsl[<id>]` brings it, for example `vecdsl[qdrant]` or `vecdsl[duckdb,chroma]` |
| `vecdsl-toolchain` | the parser, the validator and the generators, with a Java runtime of their own, so no Java is needed |

<!-- python:begin -->
The packages are files of the [GitHub release](https://github.com/EvolVEC/vecDSL/releases). The page
<https://evolvec.github.io/vecDSL/packages.html> links to them in the form that pip reads; everything else comes from
PyPI:

```bash
pip install --find-links https://evolvec.github.io/vecDSL/packages.html "vecdsl[qdrant]" vecdsl-toolchain
```

`uv pip install` takes the same option.
<!-- python:end -->

`vecdsl-toolchain` exists for Linux on x86-64 and ARM (glibc 2.28 or later), macOS on Apple silicon and Intel, and
Windows on x86-64. On another system, Alpine Linux for example, leave it out, install Java 21 or later, download
`vecdsl-cli.jar` from the release and name it:

```bash
export VECDSL_CLI_JAR=/path/to/vecdsl-cli.jar
```

The engine itself is not installed. For a server the toolchain writes a `docker-compose.yml` with the version the driver
is tested with ([generated-code.md](generated-code.md)); DuckDB and LanceDB run inside the program. Each driver's README
under [vdbc-python/drivers](../vdbc-python/drivers) has the address, the options and the variables for credentials.

## TypeScript

Node.js 22.13 or later. The packages are ES modules and carry their types.

<!-- typescript:begin -->
```bash
npm init -y && npm pkg set type=module
RELEASE=https://github.com/EvolVEC/vecDSL/releases/download/v2.0.0
PLATFORM=$(node -p "process.platform + '-' + process.arch")   # one of linux-x64, linux-arm64, darwin-x64, darwin-arm64, win32-x64
npm install $RELEASE/vecdsl-driver-0.1.0.tgz $RELEASE/vecdsl-driver-duckdb-0.1.0.tgz \
    $RELEASE/vecdsl-toolchain-0.1.0.tgz $RELEASE/vecdsl-toolchain-$PLATFORM-0.1.0.tgz
```
<!-- typescript:end -->

The program of the README, saved as `bookshop.vecDSL`, runs with this `first.mjs` (`node first.mjs`):

```js
import { readFileSync } from "node:fs";
import { connect, registerDriver } from "@vecdsl/driver";
import { driver } from "@vecdsl/driver-duckdb";

registerDriver(driver);
const connection = await connect("vecdsl:duckdb::memory:");
const statement = await connection.prepare(readFileSync("bookshop.vecDSL", "utf8"));
statement.bind("q", [1.0, 0.0, 0.0]);
const results = await statement.execute();
for await (const hit of (await results.get("nearest")).rows) console.log(hit.key, hit.score, hit.fields);
await connection.close();
```

```
1 0.993884 { title: 'Vector search in practice', price: 39.5 }
2 0.646997 { title: 'Graph databases', price: 28 }
```

On the first run the DuckDB driver downloads the DuckDB extensions vss and fts from extensions.duckdb.org. Without
access to that host, take them from PyPI instead and name their folder:

```bash
pip install --target duckdb-extensions --no-deps duckdb-core-ext-vss==2.0.0 duckdb-core-ext-fts==2.0.0
export VECDSL_DUCKDB_EXTENSIONS="$PWD/duckdb-extensions/.duckdb_extensions"
```

## Java

JDK 21 or later. The Java core and drivers are not offered as packages; they are built from a clone, with Maven for the
client libraries of the engines. [vdbc-java/README.md](../vdbc-java/README.md) has the commands and a first program. The
toolchain runs inside the Java process, so nothing else is installed.

## Command line

The release has the toolchain as one file, `vecdsl-cli.jar`, for Java 21 or later. It checks, formats, explains and
generates without a database:

```bash
java -jar vecdsl-cli.jar check --target chroma,duckdb bookshop.vecDSL
java -jar vecdsl-cli.jar gen bookshop.vecDSL --target duckdb --lang py -o out
```

On Java 24 and later, `--sun-misc-unsafe-memory-access=allow` before `-jar` silences a warning of a library. Without
Java, the runtime inside the Python package runs the same commands:

```bash
python -c "import subprocess, sys, vecdsl_toolchain as t; sys.exit(subprocess.call([t.java_path(), '-jar', t.jar_path(), *sys.argv[1:]]))" \
    check --target chroma,duckdb bookshop.vecDSL
```

[vecdsl-cli/README.md](../vecdsl-cli/README.md) describes every command. The checker for programs inside host code,
`vecdsl-lint`, is installed like the other Python packages and needs `VECDSL_CLI_JAR`
([vecdsl-lint/README.md](../vecdsl-lint/README.md)).

## Editors and the MCP server

[editors.md](editors.md) and [vecdsl-mcp/README.md](../vecdsl-mcp/README.md).

## From a clone

[development.md](development.md) builds the toolchain and every package from the sources. In short, with JDK 21, Maven
3.9, Python 3.11 and access to Maven Central:

```bash
git clone https://github.com/EvolVEC/vecDSL.git && cd vecDSL
bash ci/run_all.sh build-cli
export VECDSL_CLI_JAR="$PWD/vecdsl-cli/target/vecdsl-cli.jar"
python -m venv .venv && source .venv/bin/activate         # Windows, Git Bash: source .venv/Scripts/activate
pip install -e vdbc-python/core -e vdbc-python/drivers/duckdb
```

## When a step fails

| what you see | cause and way out |
|---|---|
| `source: .venv/bin/activate: No such file or directory` on Windows | the folder is `Scripts` there: `source .venv/Scripts/activate` in Git Bash, `.venv\Scripts\activate` in cmd and PowerShell |
| pip finds no `vecdsl-toolchain` | your Python is 32 bit, older than 3.11, or the system has no package (above): use Java and `vecdsl-cli.jar` |
| `VI000` with a text about the toolchain | neither `vecdsl-toolchain` nor Java 21 with `VECDSL_CLI_JAR` was found in this environment |
| `VC005`, no executing driver | the driver of the engine is not installed: `vecdsl[<id>]` |
| `VN003` | the client library has another version than the driver is built for. Install the driver into an environment of its own, so that pip chooses the version |
| `VN000` | the server does not answer at this address, or refuses the credentials. The message holds the engine's own words |
| `VC001` or `VC003` | the engine cannot do what a statement asks. The message names the clause; the Capability Matrix shows which engines can |

[TROUBLESHOOTING.md](troubleshooting.md) has the problems of building and of the editors.
