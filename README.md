# vecDSL

vecDSL is a domain-specific language for vector databases. You describe collections and searches in a `.vecDSL` file and
use it with any of fourteen engines. vecDSL checks the program for the engine you choose and tells you what that engine
cannot do.

```
// A small bookshop: one collection, three books and one search.
script bookshop
targets [duckdb, qdrant]
param q: vector = [1.0, 0.0, 0.0]

drop books if-exists

create collection books {
    primary id
    field id type int
    field title type varchar
    field price type float
    vector-field embedding type float_vector dim 3 metric cosine
}

insert into books
    values [
        { id: 1, title: "Vector search in practice", price: 39.5, embedding: [0.9, 0.1, 0.0] },
        { id: 2, title: "Graph databases", price: 28.0, embedding: [0.6, 0.7, 0.1] },
        { id: 3, title: "Search engines", price: 95.0, embedding: [0.8, 0.2, 0.1] }
    ]
    wait

nearest: vector-search in books
    top 2
    query vector $q
    using embedding
    output [title, price]
    where price lt 50
```

This program creates a collection, stores three books, and finds the two that are closest to a query vector and cost
less than 50. It is the file [bookshop.vecDSL](examples/programs/bookshop.vecDSL).

## Three ways to use it

| way | what you do | what you get |
|---|---|---|
| [Eclipse](#in-eclipse) | write the program in the vecDSL editor and save it | a complete Python, TypeScript and Java project, written on every save |
| [Visual Studio Code](#in-visual-studio-code) | write the program in VS Code, also inside Python, TypeScript or Java files | checks, completion and a live view of the generated code; one command writes the projects |
| [Your application](#in-your-application) | run the program directly from Python, TypeScript or Java | the results as objects, with no generated files to keep |

The language is the same in all three. The first two generate code that uses the engine's own client and runs without
vecDSL. The third runs the program through VDBC, the driver interface of vecDSL.

## In Eclipse

The Eclipse editor has completion, hovers, quick fixes and formatting, marks what an engine cannot do, and generates code
when you save. It is started from the source code; there is no update site yet.

1. Install the *Eclipse Modeling Tools* with Xtext 2.42 and import the projects of this repository, as
   [docs/editors.md](docs/editors.md#eclipse) shows.
2. Start the second Eclipse that contains the editor.
3. Open a program, for example `duckdb_demo.vecDSL` in the project `samples`, and save it. The projects are in
   `generated/`.

## In Visual Studio Code

You need Java 21 or later. Download `vscode-vecdsl-0.2.0.vsix` from the
[release](https://github.com/EvolVEC/vecDSL/releases) and install it:

```bash
code --install-extension vscode-vecdsl-0.2.0.vsix
```

Open [bookshop.vecDSL](examples/programs/bookshop.vecDSL). The link **Preview** above a statement shows the code for it,
and the view follows your typing. To write the complete projects, download `vecdsl-cli.jar` from the same release and run:

```bash
java -jar vecdsl-cli.jar gen bookshop.vecDSL --target duckdb --lang all -o out
```

Then run the generated program. For Python:

```bash
cd out/duckdb/python
pip install -r requirements.txt
python bookshop.py
```

For the search, this is part of the generated code for Qdrant:

```python
def nearest(self, q):
    return rt.vector_search(
        self.client,
        collection={"name": "books", "key": "id", "key_type": "int"},
        field="embedding",
        vector=q,
        limit=2,
        metric="cosine",
        filter={"must": [{"key": "price", "range": {"lt": 50}}]},
        output=["title", "price"],
    )
```

[docs/generated-code.md](docs/generated-code.md) describes the projects and how to run them against a server.
[docs/editors.md](docs/editors.md) has both editors in detail, and every other editor with the Language Server Protocol.

## In your application

The same program runs from Python, TypeScript and Java through VDBC, the driver interface of vecDSL. The examples below
run on DuckDB, which works inside your process, so there is no server to start. Save the program above as
`bookshop.vecDSL` in your project folder first.

**Python** 3.11 or later:

<!-- install:begin -->
```bash
python -m venv .venv                      # python3 where there is no python
source .venv/bin/activate                 # Windows, Git Bash: source .venv/Scripts/activate
pip install --find-links https://evolvec.github.io/vecDSL/packages.html "vecdsl[duckdb]" vecdsl-toolchain
```
<!-- install:end -->

Save this as `first.py` and run `python first.py`:

```python
from vecdsl import vdbc

program = open("bookshop.vecDSL", encoding="utf-8").read()

with vdbc.connect("vecdsl:duckdb::memory:") as connection:
    statement = connection.prepare(program)
    statement.bind("q", [1.0, 0.0, 0.0])
    for hit in statement.execute()["nearest"].rows():
        print(hit.score, hit.fields)
```

```
0.993884 {'title': 'Vector search in practice', 'price': 39.5}
0.646997 {'title': 'Graph databases', 'price': 28}
```

**TypeScript or JavaScript**, Node.js 22.13 or later. The packages are ES modules with their types; the install line
for your platform is in [docs/install.md](docs/install.md#typescript). Save this as `first.mjs` and run `node first.mjs`:

```js
import { readFileSync } from "node:fs";
import { connect, registerDriver } from "@vecdsl/driver";
import { driver } from "@vecdsl/driver-duckdb";

registerDriver(driver);
const connection = await connect("vecdsl:duckdb::memory:");
const statement = await connection.prepare(readFileSync("bookshop.vecDSL", "utf8"));
statement.bind("q", [1.0, 0.0, 0.0]);
const results = await statement.execute();
for await (const hit of (await results.get("nearest")).rows) console.log(hit.score, hit.fields);
await connection.close();
```

**Java** 21 or later. The Java packages are built from a clone of this repository
([vdbc-java/README.md](vdbc-java/README.md) has the three commands). Save this as `First.java`:

```java
import java.nio.file.Files;
import java.nio.file.Path;
import org.ftn.vecdsl.vdbc.Connection;
import org.ftn.vecdsl.vdbc.Hit;
import org.ftn.vecdsl.vdbc.PreparedStatement;
import org.ftn.vecdsl.vdbc.Registry;

public class First {
    public static void main(String[] args) throws Exception {
        String program = Files.readString(Path.of("bookshop.vecDSL"));
        try (Connection connection = Registry.get().connect("vecdsl:duckdb::memory:")) {
            PreparedStatement statement = connection.prepare(program);
            statement.bind("q", new float[] {1.0f, 0.0f, 0.0f});
            for (Hit hit : statement.execute().get("nearest").rows()) {
                System.out.println(hit.score() + " " + hit.fields());
            }
        }
    }
}
```

Run it with the built jars on the class path, as the Java page shows. All three print the same two books.

A program can also be written as text inside your code, as most of the [examples](examples/README.md) do, and the
TypeScript and Java examples there are complete files you can copy.

## Examples

| I want to | example |
|---|---|
| see a complete program for the editors | [bookshop.vecDSL](examples/programs/bookshop.vecDSL) |
| run a first search from Python | [01_first_search.py](examples/python/01_first_search.py) |
| filter by price, category or any other field | [02_filters.py](examples/python/02_filters.py) |
| combine vector and keyword search | [03_hybrid_search.py](examples/python/03_hybrid_search.py) |
| update and delete records | [04_update_and_delete.py](examples/python/04_update_and_delete.py) |
| run the same program on another engine | [05_switch_engine.py](examples/python/05_switch_engine.py) |
| know what an engine supports before I choose it | [06_check_before_running.py](examples/python/06_check_before_running.py) |
| find passages for a language model (RAG) | [07_ask_your_documents.py](examples/python/07_ask_your_documents.py) |
| start in TypeScript or Java | [first_search.mjs](examples/typescript/first_search.mjs), [FirstSearch.java](examples/java/FirstSearch.java) |

[examples](examples/README.md) says how to run them. [The samples](org.ftn.vecDSL.tests/samples) are larger programs, two or
more for each engine.

## What is in this repository

Everything vecDSL needs lives in this one repository on purpose: the language, the drivers for every engine in three hosts,
the tools and the editors version, test and release together, under one tag. The table says what each top-level folder
is; [docs/development.md](docs/development.md#repository-layout) has the detail.

| folder | what it is |
|---|---|
| `org.ftn.vecDSL/` and its `.ide`, `.ui`, `.tests`, `.ui.tests` siblings | the language: grammar, checks, the generator for each engine, the editor services, the Eclipse editor, and their tests |
| `spec/` | the language specification: grammar, metamodel, keywords |
| `vdbc/` | VDBC, the driver interface: its specification, its decisions, and the API declarations of the three hosts |
| `vdbc-python/`, `vdbc-typescript/`, `vdbc-java/` | the VDBC core and one driver per engine, in each host |
| `vdbc-tck/` | the conformance tests every driver passes |
| `vecdsl-cli/`, `vecdsl-lsp/`, `vecdsl-lint/`, `vecdsl-mcp/` | the command line, the language server, the linter, the MCP server |
| `vscode-vecdsl/` | the Visual Studio Code extension |
| `builders/` | program builders for Python, TypeScript and Java, and the generator that produces them |
| `examples/` | the example programs above, with a script that runs them all |
| `docs/` | guides: installation, editors, generated code, errors, moving to another engine, development |
| `coverage-site/` | the Capability Matrix site |
| `ci/`, `tools/`, `.github/` | the checks: the scripts behind every pull request check, the architecture rules, the workflows |

## Engines

| engine | name | runs as |
|---|---|---|
| Chroma | `chroma` | server |
| DuckDB with the vss and fts extensions | `duckdb` | library in your program |
| Elasticsearch | `elasticsearch` | server |
| LanceDB | `lancedb` | library in your program |
| Milvus | `milvus` | server |
| MongoDB (Atlas Local) | `mongodb` | server |
| OpenSearch | `opensearch` | server |
| Oracle AI Database 26ai | `oracledb` | server |
| Pinecone | `pinecone` | managed service |
| PostgreSQL with pgvector | `pgvector` | server |
| Qdrant | `qdrant` | server |
| Redis Open Source | `redis` | server |
| Vespa | `vespa` | server |
| Weaviate | `weaviate` | server |

The name goes into `targets [ ... ]` of a program, after `--target` on the command line, and into the address in an
application. To run a program on another engine from Python, install its driver and change the address:

```bash
pip install --find-links https://evolvec.github.io/vecDSL/packages.html "vecdsl[qdrant]"
```

```python
vdbc.connect("vecdsl:qdrant:http://localhost:6333")
```

The [Capability Matrix](https://evolvec.github.io/vecDSL/) shows what each engine supports. The
[release notes](docs/releases/v2.0.0.md#engines-and-hosts) list the tested versions.

## When an engine cannot do something

Chroma has no exact search. If a program for Chroma asks for one, the editors mark the line while you write, and an
application gets the reason before any statement runs:

```
CapabilityError: statement nearest is refused: unsupported on chroma: Chroma searches its HNSW graph and has no exhaustive search option
```

## Other tools

| tool | for |
|---|---|
| [command line](vecdsl-cli/README.md) | check, format, explain and generate, for example in a build |
| [vecdsl-lint](vecdsl-lint/README.md) | check the programs inside Python, TypeScript and Java files |
| [MCP server](vecdsl-mcp/README.md) | let an AI assistant check, explain, generate and run programs |
| [builders](builders/README.md) | write a program as typed Python, TypeScript or Java code |

## When to use it

vecDSL fits when you compare engines, may change the engine later, or let a tool write queries that must be checked
before they run.

It is not the right tool when you use one engine and will stay with it, when you depend on options that only one engine
has, or when you need the engine's raw scores: vecDSL converts scores to one scale and rounds them to six decimals.

Changing the engine is less work, but not none. Some searches have to be changed, and vecDSL does not copy your records.
[docs/moving-to-another-engine.md](docs/moving-to-another-engine.md) shows a complete move.

## Status

The language is specified and versioned. The packages have 0.x versions, so their interfaces can still change. Please
read the [known issues](docs/releases/v2.0.0.md#known-issues) before you use vecDSL in production.

## Learn more

| | |
|---|---|
| Install for TypeScript, Java or another engine | [docs/install.md](docs/install.md) |
| Eclipse, VS Code and other editors | [docs/editors.md](docs/editors.md) |
| Generated projects | [docs/generated-code.md](docs/generated-code.md) |
| Every rule of the language | [spec/GRAMMAR.md](spec/GRAMMAR.md) |
| Error codes | [docs/errors.md](docs/errors.md) |
| All documents | [docs/README.md](docs/README.md) |
| Contribute | [CONTRIBUTING.md](CONTRIBUTING.md) |
| Ask a question or report a problem | [.github/SUPPORT.md](.github/SUPPORT.md) |

## Citation and license

If you use vecDSL in research, please cite the [paper about its first version](docs/releases/v2.0.0.md#how-to-cite) and
name the version you used. The version of the paper is the release `v1.0`.

Copyright 2025-2026 Elena Akik. Licensed under the [Apache License 2.0](LICENSE), see also [NOTICE](NOTICE). The code that
vecDSL generates from your programs is yours, under any terms.
