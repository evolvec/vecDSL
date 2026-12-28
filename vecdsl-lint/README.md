# vecdsl-lint

Checks the vecDSL programs inside your Python, TypeScript, JavaScript and Java files, at their place in the file:

```
$ vecdsl-lint examples
examples/catalog.py:37:74: error org.eclipse.xtext.diagnostics.Diagnostic.Linking Couldn't resolve reference to VectorField 'embeding'.
```

## Install

```bash
pip install --find-links https://evolvec.github.io/vecDSL/packages.html vecdsl-lint
export VECDSL_CLI_JAR=/path/to/vecdsl-cli.jar
vecdsl-lint src/
```

You need Python 3.11, Java 21 (or later) and the file `vecdsl-cli.jar` from the
[release](https://github.com/EvolVEC/vecDSL/releases).

## Which text it checks

| form | example |
|---|---|
| the text that you pass to `prepare`, if it starts with `script` | `connection.prepare("""script ...""")` |
| text after a comment `language=vecdsl` | `# language=vecdsl` in Python, `// language=vecdsl` in TypeScript and Java |
| the `vecdsl` template of TypeScript | ``vecdsl`script ...` `` |
| the first argument of `Vecdsl.program(` or `Vecdsl.of(` in Java | `Vecdsl.program("""script ...""")` |

Each program is checked alone. Do not build programs with string formatting: the linter reports it, because values belong
into parameters (`$name`). A comment `vecdsl-lint: ignore` on the line where the program starts skips it.
[EMBEDDING.md](EMBEDDING.md) has the exact rules.

## Options

| option | meaning |
|---|---|
| `--target <engine>` | also report what this engine cannot do |
| `--fail-on error\|warning\|information\|never` | what makes the command fail; default `error` |
| `--json <file>`, `--sarif <file>` | write a report; `-` prints it |
| `--exclude <pattern>` | skip files and folders with this name; can be repeated |
| `--jar <file>` | the file `vecdsl-cli.jar`, instead of `VECDSL_CLI_JAR` |
| `--list` | only list the programs that were found |
| `--quiet` | print nothing |

The command returns 0 when it finds nothing, 1 when it finds a problem, and 2 when it could not run.

## Before every commit

```yaml
repos:
  - repo: local
    hooks:
      - id: vecdsl-lint
        name: vecdsl-lint
        entry: vecdsl-lint
        language: system
        types_or: [python, ts, tsx, javascript, jsx, java]
        require_serial: true
```

This is the configuration of [pre-commit](https://pre-commit.com). `VECDSL_CLI_JAR` must be set where it runs.

To work on the linter, see [docs/internals/tools.md](../docs/internals/tools.md).
