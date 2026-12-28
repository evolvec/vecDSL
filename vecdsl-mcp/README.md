# vecDSL for AI assistants (MCP server)

Lets an AI assistant such as Claude write, check, explain, generate and run vecDSL programs. It works with every client that
supports the Model Context Protocol (MCP).

## Install

<!-- mcp-install:begin -->
```
pip install --find-links https://evolvec.github.io/vecDSL/packages.html vecdsl-mcp "vecdsl[duckdb]" vecdsl-toolchain
```
<!-- mcp-install:end -->

You need Python 3.11 or later. Add the driver of every engine the assistant should use, for example `vecdsl[qdrant]`. Then
check the installation:

```bash
vecdsl-mcp --check
```

## Connect it

The examples use a DuckDB database in memory. It is empty at every start, so the assistant can try things without harm. Use
the full path of the program; in Windows it is `.venv/Scripts/vecdsl-mcp.exe`.

**Claude Code**, in the folder of your project:

```bash
claude mcp add vecdsl --env VECDSL_MCP_URL=vecdsl:duckdb::memory: -- "$PWD/.venv/bin/vecdsl-mcp" --allow-write
```

**Claude Desktop**: open **Settings > Developer > Edit Config**, add this entry, and restart the app. Other clients use the
same entry in their own configuration file.

```json
{
  "mcpServers": {
    "vecdsl": {
      "command": "/path/to/project/.venv/bin/vecdsl-mcp",
      "args": ["--allow-write"],
      "env": { "VECDSL_MCP_URL": "vecdsl:duckdb::memory:" }
    }
  }
}
```

Then ask, for example: "Write a vecDSL program for Qdrant that stores products and finds the three closest ones under 50
euros, and check it."

## Your own database

Describe the connections in a file and start the server with `--config connections.toml`:

```toml
row_limit = 100
timeout_ms = 30000

[connections.catalog]
url = "vecdsl:duckdb:./catalog.duckdb"
description = "the product catalogue"

[connections.catalog.options]
readOnly = true
```

What protects your data:

- **The assistant cannot write** unless you start the server with `--allow-write`. With `read_only = true` a connection stays
  read-only even then.
- **It sees only the connections in your configuration.** It cannot name another address, host or password.
- **Passwords stay out of the file.** The driver reads them from environment variables.
- **Results are limited**: at most 100 rows per search and 30 seconds per call, unless you change it. Vectors are never sent
  to the assistant.

For a database that matters, also use a database user who may only read.

| setting | in the file | environment variable | option |
|---|---|---|---|
| connections | `[connections.<name>]` with `url`, `description`, `read_only`, `options` | `VECDSL_MCP_URL` for a single one | |
| configuration file | | `VECDSL_MCP_CONFIG` | `--config` |
| rows per result, 1 to 10000 | `row_limit` | `VECDSL_MCP_ROW_LIMIT` | `--row-limit` |
| time per call in milliseconds | `timeout_ms` | `VECDSL_MCP_TIMEOUT_MS` | `--timeout-ms` |
| writing | | | `--allow-write` |

An option overrides the environment, and the environment overrides the file.

## What the assistant gets

| tool | does |
|---|---|
| `vecdsl_validate` | checks a program, for one engine or for the language alone |
| `vecdsl_explain` | says how each engine does each part of a program |
| `vecdsl_capabilities` | lists what an engine supports |
| `vecdsl_generate` | writes the Python, TypeScript or Java project for an engine |
| `vecdsl_execute` | runs a program on one of your connections |

It can also read the grammar, the meaning of every construct and the sample programs, and it offers two prompts:
`write_vecdsl_program` and `fix_vecdsl_program`. If a tool fails, the answer holds an error code from
[docs/errors.md](../docs/errors.md).

By default the server talks over standard input and output. `--transport streamable-http` serves HTTP on 127.0.0.1:8765
instead.

To work on the server, see [docs/internals/tools.md](../docs/internals/tools.md).
