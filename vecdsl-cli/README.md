# vecdsl, the command line

Checks, formats, explains and generates vecDSL programs without an editor and without a database, for example in a build.

## Install

Download `vecdsl-cli.jar` from the [release](https://github.com/EvolVEC/vecDSL/releases). You need Java 21 or later.

```bash
java -jar vecdsl-cli.jar check bookshop.vecDSL
```

Below, `vecdsl` stands for `java -jar vecdsl-cli.jar`. In a clone it is `vecdsl-cli/bin/vecdsl.sh`, or
`vecdsl-cli\bin\vecdsl.cmd` on Windows. The examples use [bookshop.vecDSL](../examples/programs/bookshop.vecDSL).

An engine is named by its id: `chroma`, `duckdb`, `elasticsearch`, `lancedb`, `milvus`, `mongodb`, `opensearch`, `oracledb`,
`pgvector`, `pinecone`, `qdrant`, `redis`, `vespa` or `weaviate`.

## check: find mistakes

```
$ vecdsl check bookshop.vecDSL
bookshop.vecDSL:29:11: error org.eclipse.xtext.diagnostics.Diagnostic.Linking Couldn't resolve reference to Field 'cost'.
1 program, 1 error, 0 warnings
```

It warns about everything that the engines in the line `targets [...]` do not support. `--target` asks about other engines:

```
$ vecdsl check --target chroma exact.vecDSL
exact.vecDSL:27:21: warning vecdsl.coverage.unsupported unsupported on chroma: Chroma searches its HNSW graph and has no exhaustive search option
see https://evolvec.github.io/vecDSL/#engines=chroma&constructs=VectorSearch.exact
```

The link shows the constructs that the engine refuses in the Capability Matrix.

| option | meaning |
|---|---|
| `--target <engine,...>` | check for these engines |
| `--no-coverage` | check the language only |
| `--json` | print JSON; with several programs, `-o <folder>` writes one file each |

You can give several files, or a folder. Warnings do not make the command fail.

## gen: write code

```
$ vecdsl gen bookshop.vecDSL --target duckdb --lang py -o out
wrote out/duckdb/python/bookshop.py
wrote out/duckdb/python/vecdsl_duckdb_runtime.py
wrote out/duckdb/python/requirements.txt
wrote out/duckdb/README.md
4 files
```

| option | meaning |
|---|---|
| `--target <engine,...>` or `all` | the engines; if the program has a line `targets [...]`, only engines from it |
| `--lang py,ts,java` or `all` | the languages; default all |
| `-o <folder>` | where to write; existing files are replaced |
| `--dry-run` | only list the files |
| `--manifest` | also write a file with the versions and checksums; for one engine and one language |

[docs/generated-code.md](../docs/generated-code.md) shows how to run the result.

## explain: see what an engine does

```
$ vecdsl explain bookshop.vecDSL --statement nearest --target duckdb
statement nearest (Method VectorSearch), line 24
  VectorSearch.topK
    duckdb: native
      python: LIMIT n
...
```

| status | meaning |
|---|---|
| `native` | the engine has it |
| `concealed` | vecDSL reaches the same result with several calls |
| `unsupported` | the engine does not have it; the reason follows |
| `not-applicable` | it has no meaning on this engine |

`--json` prints JSON.

## coverage: compare engines

```
$ vecdsl coverage --target chroma --construct VectorSearch.exact
chroma  VectorSearch.exact  unsupported  Chroma searches its HNSW graph and has no exhaustive search option
```

Without options it prints a summary of all engines. `--status` filters by status. The
[Capability Matrix](https://evolvec.github.io/vecDSL/) shows the same data in the browser.

## fmt: format

`vecdsl fmt program.vecDSL` prints the formatted program. `--write` changes the files, and `--check` only lists the files
that would change. `--width` sets the line length up to which a statement stays on one line (100), `--indent` the
indentation (4 spaces, or `tab`).

## ir: read a program with other tools

`vecdsl ir program.vecDSL -o program.json` writes the program as JSON, with every name resolved. The format is described in
[spec/README.md](../spec/README.md). `--hash` prints a checksum that stays the same when only the layout changes.

## serve and version

`vecdsl serve` answers requests from other programs over standard input and output; the Python and TypeScript packages use
it ([PROTOCOL.md](PROTOCOL.md)). `vecdsl version` prints the versions.

## Exit status

| status | meaning |
|---|---|
| 0 | everything is fine |
| 1 | a program has errors, or a file would be reformatted |
| 2 | a command or an option is wrong |
| 3 | an internal error; `--verbose` shows the details |

On Java 24 and later, `--sun-misc-unsafe-memory-access=allow` before `-jar` avoids a warning at the start.
[BUILD.md](BUILD.md) builds the jar from the sources.
