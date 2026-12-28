# Writing vecDSL in an editor

vecDSL files end in `.vecDSL`. Every editor below checks the program while you type, completes keywords and names, shows
help on hover, formats, and warns when an engine in the line `targets [...]` cannot do what a statement asks.

| | Eclipse | Visual Studio Code | other editors |
|---|---|---|---|
| install | from the source code | one file from the release | the language server, one file from the release |
| view the code of a statement | hover over its label | live preview beside the program | depends on the editor |
| write the complete projects | on every save | with the command line | with the command line |
| programs inside Python, TypeScript and Java files | no | yes | no |

## Visual Studio Code

You need VS Code 1.91 or later and Java 21 or later.

1. Download `vscode-vecdsl-0.2.0.vsix` from the [release](https://github.com/EvolVEC/vecDSL/releases).
2. Install it: `code --install-extension vscode-vecdsl-0.2.0.vsix`, or in the Extensions view **...** > **Install from
   VSIX**.
3. Open a program, for example [bookshop.vecDSL](../examples/programs/bookshop.vecDSL).

Things to try in this file:

- Change `price lt 50` to `cost lt 50`: the name is marked, because the collection has no field `cost`.
- Add `chroma` to the line `targets` and the word `exact` after `using embedding`: the editor says that Chroma has no
  exact search.
- Press Ctrl+Space inside a statement: the list shows what each engine supports.
- Click **Preview** above a statement: the generated code opens beside the program and follows your typing.

To write the generated projects to a folder, use the [command line](generated-code.md). All settings and commands are in
[vscode-vecdsl/README.md](../vscode-vecdsl/README.md).

## Eclipse

There is no update site yet. You start the editor from the source code, which takes about ten minutes the first time.

1. Install the package *Eclipse Modeling Tools* and in it Xtext 2.42 (**Help > Install New Software**, the Xtext update
   site). You need Java 21.
2. Clone this repository and import its projects: **File > Import > General > Existing Projects into Workspace**, select
   the clone, tick **Search for nested projects** and take `org.ftn.vecDSL`, `org.ftn.vecDSL.ide` and
   `org.ftn.vecDSL.ui`.
3. Right-click `org.ftn.vecDSL.ui` and choose **Run As > Eclipse Application**. A second Eclipse opens, with the editor.
4. In the second Eclipse, import the project `samples` from the folder `org.ftn.vecDSL.tests/samples` in the same way.
5. Open `duckdb_demo.vecDSL`, change something and save.

Saving writes a Python, a TypeScript and a Java project for each engine in the line `targets [...]`, into
`generated/<engine>/` of the project `samples`. [generated-code.md](generated-code.md) shows how to run them. You can
change the output folder under **Properties > VecDSL > Compiler**.

| action | how |
|---|---|
| complete | Ctrl+Space; what an engine does not support is listed last, with the reason |
| format | Ctrl+Shift+F; a file with a syntax error stays as it is |
| quick fix | Ctrl+1 on a marked line |
| help | hover over a keyword: what it means and how each engine does it |
| generated code of one statement | hover over the statement's label, for example `similar` |

Statements up to 100 columns stay on one line when you format. The preference `vecdsl.format.shortStatementWidth` changes
this.

## Other editors

Any editor that supports the Language Server Protocol can use `vecdsl-lsp.jar` from the
[release](https://github.com/EvolVEC/vecDSL/releases). It needs Java 21 or later. Let the editor start this command for files
that end in `.vecDSL`:

```bash
java -jar vecdsl-lsp.jar
```

[vecdsl-lsp/README.md](../vecdsl-lsp/README.md) lists what the server offers.
