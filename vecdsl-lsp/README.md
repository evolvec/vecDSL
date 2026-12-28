# vecdsl-lsp, the language server

Gives any editor with the Language Server Protocol the vecDSL services: errors and warnings, completion, hover, quick fixes
and formatting. For Visual Studio Code use the [extension](../vscode-vecdsl/README.md), which contains this server.

## Start it

You need Java 21 or later and the file `vecdsl-lsp.jar` from the [release](https://github.com/EvolVEC/vecDSL/releases). Let
your editor start this command for files that end in `.vecDSL` (language id `vecdsl`):

```bash
java -jar vecdsl-lsp.jar
```

It talks over standard input and output.

| option | meaning |
|---|---|
| `--log <file>` | write errors of the server to a file |
| `--socket <port>` | listen on a port of this machine instead |
| `version` | print the versions and stop |

On Java 24 and later, `--sun-misc-unsafe-memory-access=allow` before `-jar` avoids a warning at the start.

## What it offers

| service | what you see |
|---|---|
| diagnostics | syntax errors, broken rules, and one warning for each thing that an engine in `targets [...]` does not support |
| completion | proposals with their status on each engine; unsupported ones last |
| hover | the meaning of a keyword and how each engine does it |
| code actions | quick fixes |
| formatting | the whole file or a selection |
| definition, references, rename, outline | as usual |

The server never writes files.

## Generated code

A client can ask for the generated code of an open program with the request `vecdsl/generate`:

```
{"jsonrpc": "2.0", "id": 7, "method": "vecdsl/generate",
 "params": {"uri": "file:///.../bookshop.vecDSL", "target": "qdrant", "language": "py",
            "range": {"start": {"line": 22, "character": 0}, "end": {"line": 22, "character": 0}}}}
```

The answer holds the files, and in `sections` the lines that belong to the statement at `range`. Without `target` it holds
only the statements and engines of the program.

To build or test the server, see [BUILD.md](BUILD.md) and [docs/internals/tools.md](../docs/internals/tools.md).
