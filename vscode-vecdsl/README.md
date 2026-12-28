# vecDSL for Visual Studio Code

Write vecDSL programs in `.vecDSL` files or inside Python, TypeScript, JavaScript and Java. The extension marks errors, warns
when an engine cannot do what a statement asks, completes, explains, formats, and shows the generated code while you type.

## Install

You need VS Code 1.91 or later and Java 21 or later.

1. Download `vscode-vecdsl-0.2.0.vsix` from the [release](https://github.com/EvolVEC/vecDSL/releases). The extension is not in
   the Marketplace yet.
2. Run `code --install-extension vscode-vecdsl-0.2.0.vsix`, or choose **...** > **Install from VSIX** in the Extensions view.

If Java is not found, set `vecdsl.java.home` to the folder of your Java 21.

## First steps

Create a file `bookshop.vecDSL`:

```
script bookshop
targets [duckdb, qdrant]
param q: vector = [1.0, 0.0, 0.0]

create collection books {
    primary id
    field id type int
    field title type varchar
    vector-field embedding type float_vector dim 3 metric cosine
}

nearest: vector-search in books
    top 2
    query vector $q
    using embedding
    output [title]
```

Click **Preview** above `nearest`: the generated Python for DuckDB opens beside it.

| to | do |
|---|---|
| see all problems | Ctrl+Shift+M |
| complete | Ctrl+Space; each proposal shows its status on the engines of the program |
| get help | hover over a keyword, a field or a parameter |
| fix a problem | Ctrl+. on the marked text |
| format | Shift+Alt+F |
| see the generated code | the link **Preview** above a statement, or the command *vecDSL: Preview Generated Code* |

The extension shows generated code; the [command line](https://github.com/EvolVEC/vecDSL/blob/main/docs/generated-code.md) writes it to a folder.

## Inside Python, TypeScript, JavaScript and Java

The extension also reads programs that stand as text in your code:

| form | example |
|---|---|
| the text that you pass to `prepare`, if it starts with `script` | `connection.prepare("""script ...""")` |
| text after a comment `language=vecdsl` | `# language=vecdsl` in Python, `// language=vecdsl` in TypeScript and Java |
| the `vecdsl` template of TypeScript | ``vecdsl`script ...` `` |

Each program is checked alone. Use parameters (`$name`) for values; the extension warns when a program is put together with
string formatting. A Java text block is coloured only when `/* language=vecdsl */` stands before it. The same checks run in a
build with [vecdsl-lint](https://github.com/EvolVEC/vecDSL/blob/main/vecdsl-lint/README.md).

## Settings

| Setting | Default | Meaning |
| --- | --- | --- |
| `vecdsl.java.home` | empty | Java home whose `bin/java` runs the server; empty: `JAVA_HOME`, else the `java.home` of the `java` on the PATH |
| `vecdsl.lsp.jar` | empty | the server jar; empty: the jar in the extension's `server` folder |
| `vecdsl.lsp.log` | empty | log file passed to the server as `--log`; relative to the first workspace folder; empty: the server's standard error goes to the output channel |
| `vecdsl.trace.server` | `off` | protocol trace (`messages`, `verbose`) in the output channel "vecDSL Language Server" |
| `vecdsl.preview.codeLens` | `true` | the preview code lenses |
| `vecdsl.preview.target` | empty | the lens target; empty: the program's first target, else the server's first |
| `vecdsl.preview.language` | `python` | the lens language: `python`, `typescript` or `java` |
| `vecdsl.embedded.enabled` | `true` | vecDSL diagnostics, hovers and completions inside host-language strings |
| `vecdsl.embedded.delay` | `300` | milliseconds after the last edit before a host document's strings are checked again |

The Java, jar and log settings are read when the server starts: at activation and on "vecDSL: Restart Language Server".

## Commands

- **vecDSL: Restart Language Server**: stops the server (shutdown and exit; the JVM ends), reads the settings, finds
  Java again and starts a new server.
- **vecDSL: Show Server Log**: the log file of `vecdsl.lsp.log`, or the output channel "vecDSL Language Server"
  (the Java found, the command line, the server's standard error, the trace).
- **vecDSL: Preview Generated Code**: picks a target (the program's targets, or all 14 when it declares none) and a
  host language, then opens the preview of the statement at the cursor.

To build the extension, see [BUILD.md](BUILD.md).
