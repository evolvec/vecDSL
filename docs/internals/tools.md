# The tools from the inside

## Builders

The typed layers are generated from the schema `spec/ir/vecdsl-ir-1.1.schema.json` and the grammar. Never edit them by hand:

```bash
python builders/generator/run.py all          # Python, TypeScript, Java and NAMING.md
python builders/generator/run.py all --check  # fails when a file is out of date
bash ci/builders.sh                           # builds and tests all three
```

The tests turn every sample into builder code and back, and require the same checksum as the text. The design is in
[vdbc/BUILDERS.md](../../vdbc/BUILDERS.md).

## vecdsl-lint

```bash
pip install -e "vecdsl-lint[test]"
python -m pytest vecdsl-lint/tests
bash ci/lint.sh
```

Which text counts as a program is specified in [EMBEDDING.md](../../vecdsl-lint/EMBEDDING.md). The linter, the VS Code extension
and `@vecdsl/tag` follow it and share the test files in `vecdsl-lint/fixtures`.

## vecdsl-mcp

```bash
pip install -e vdbc-python/core -e vdbc-python/drivers/duckdb -e "vecdsl-mcp[dev]"
python -m pytest vecdsl-mcp/tests
python vecdsl-mcp/tools/sync_resources.py     # the shipped copies of spec/ are current
```

## vecdsl-lsp

`mvn -q clean package` in `vecdsl-lsp/` builds and tests the server; [BUILD.md](../../vecdsl-lsp/BUILD.md) has the details. The
answer of `initialize` announces the request `vecdsl/generate` under `experimental`.

## vscode-vecdsl

[BUILD.md](../../vscode-vecdsl/BUILD.md). The highlighting is generated from the grammar (`npm run check-grammar`).

## The toolchain packages

`vdbc-python/toolchain/tools/build_wheel.py` builds the Python package, and
`vdbc-typescript/toolchain/tools/build_package.py` the npm packages from the same parts.
