# vecDSL embedded in host-language strings: detection and position mapping

References such as "VDBC 6.4" name a section of [vdbc/SPEC.md](../vdbc/SPEC.md).

Version 2 specifies the `vecdsl` tag of
`@vecdsl/tag` (section 9: every `${...}` is a bound parameter, allowed in value positions only) and detects the Java
helper `Vecdsl.program(` / `Vecdsl.of(` (sections 2.3 and 10); nothing else changes. This document is the one specification of which string literals of a Python,
TypeScript, JavaScript or Java file hold a vecDSL program, what text the program is, and how a position in that text
maps back to the host file. Two implementations follow it and are tested against the same fixtures
(`fixtures/embedding/`): `vecdsl-lint` (Python, this folder) and the VS Code extension (`vscode-vecdsl/src/embedded/`,
TypeScript). Neither carries a vecDSL parser: the fragment text goes to the toolchain (`vecdsl serve`, the language
server), which reports what it reports for a `.vecDSL` file.

The key words MUST, SHOULD and MAY are used as in RFC 2119.

## 1. Terms

- **Host file**: a file with extension `.py` (Python), `.ts`, `.tsx`, `.mts`, `.cts` (TypeScript), `.js`, `.mjs`, `.cjs`,
  `.jsx` (JavaScript) or `.java` (Java), read as UTF-8 (a byte order mark is dropped, as editors drop it).
- **Literal**: one string literal of the host language as its lexer reads it: Python `'...'`, `"..."`, `'''...'''`,
  `"""..."""` with the prefixes `u`, `r`, `f`, `rf`, `fr` in any case (bytes literals are not text and never hold a
  program); TypeScript and JavaScript `'...'`, `"..."` and template literals `` `...` ``; Java `"..."` and text blocks
  `"""..."""`. Python implicit concatenation (`"a" "b"`, adjacent literals with only whitespace, line breaks and
  comments between them) is one literal, as Python's own parser makes it one constant.
- **Value**: the string the host program holds at run time: escapes interpreted, Python and template line breaks
  normalized to LF, Java text blocks with incidental indentation and trailing spaces removed (JLS 3.10.6).
- **Fragment**: a literal that this document classifies as vecDSL, with its **text**, the value in which every
  interpolation is replaced by a placeholder (section 4).
- **Form**: the rule that classified it: `marker`, `tag` or `call` (section 2).

## 2. Detection

A literal is a fragment when one of the three forms applies. When several apply, the form recorded is the first of
`marker`, `tag`, `call`; the literal is one fragment either way.

### 2.1 Marker comment (`marker`, all hosts)

A **marker** is a comment whose text, after its delimiters (`#`, `//`, `/*` and `*/`, a leading `*` of `/**`) and
surrounding whitespace are removed, is `language=vecdsl`, compared without regard to case, optionally followed by
whitespace and further `key=value` words, which are ignored. This is the comment JetBrains IDEs read for language
injection (`// language=SQL`), so an IntelliJ, PyCharm or WebStorm user who installs a vecDSL plugin later gets the same
regions.

```python
# language=vecdsl
CATALOG = """script productCatalog ..."""
```

```java
String program = /* language=vecdsl */ """
    script productCatalog
    ...""";
```

A marker applies to the **first literal that begins after it**, provided that the marker and the literal belong to one
statement:

- Python: no `NEWLINE` token (the end of a logical line, as `tokenize` reports it) lies between them. A marker on a line
  of its own applies to the next statement; a marker at the end of a statement's line applies to nothing.
- TypeScript, JavaScript, Java: none of the tokens `;`, `{`, `}` lies between them.
- In every host, a second marker between them takes over (the first one applies to nothing).

A marker that applies to no literal is reported as `VL002` (section 6). A marker that applies to a Python bytes literal
is reported as `VL002` as well.

TypeScript and JavaScript without semicolons: a marker before a statement that holds no literal applies to the first
literal of the next statement when no `;`, `{` or `}` separates them. Write the marker directly before the literal
(`/* language=vecdsl */ "..."`) or on the line before the declaration that holds it.

### 2.2 Tagged template (`tag`, TypeScript and JavaScript)

A template literal whose tag is the identifier `vecdsl` (``vecdsl`script ...` ``, with only whitespace or comments
between the tag and the backquote, and no `.` or `?.` before the tag) is a fragment. The tag function is
`@vecdsl/tag` (`vdbc-typescript/tag/`); what its interpolations mean is section 9.

### 2.3 First argument of `prepare` (`call`, all hosts)

A literal is a fragment when all of these hold:

1. it is the first argument of a call of a function or method named `prepare`: the token `prepare` followed by `(`
   and then directly by the literal (only whitespace, line breaks and comments between; a parenthesized argument
   `prepare(("..."))` does not count). Python: an `ast.Call` whose function is the name `prepare` or an attribute
   `.prepare`, whose first positional argument is the literal and whose source has only `(` between the function and
   the literal.
2. the host file imports the VDBC module of its host:
   - Python: `import vecdsl`, `import vecdsl.<m>`, `from vecdsl import ...`, `from vecdsl.<m> import ...` anywhere in
     the file (absolute imports only);
   - TypeScript, JavaScript: an `import ... from "@vecdsl/driver"`, `import "@vecdsl/driver"`, `export ... from
     "@vecdsl/driver"`, `require("@vecdsl/driver")` or `import("@vecdsl/driver")`, the specifier being
     `@vecdsl/driver` or beginning with `@vecdsl/driver/` (VDBC 11);
   - Java: an import declaration (static or not, single or on demand) of `org.ftn.vecdsl.vdbc` or a name beginning with
     `org.ftn.vecdsl.vdbc.`, or a package declaration of such a package (VDBC 11).
3. **content guard**: its text, after leading whitespace and vecDSL comments (`// ...`, `/* ... */`), begins with the
   keyword `script` followed by whitespace, a comment start or the end of the text. Every vecDSL program begins so (the
   grammar's rule `Script`).

Rule 1 alone would take `cursor.prepare("SELECT ...")` from a database API; rule 2 restricts the form to files that use
VDBC, and rule 3 rejects every SQL statement, since no SQL statement begins with `script`. A literal that fails a rule
of this form is ordinary host code and gets no finding. The marker and the tag have no guard: they state the intent, so
an empty or wrong program under them is reported.

In Java the same rules take the first argument of the embedded helper's `Vecdsl.program(` and `Vecdsl.of(` in place of
`prepare(` (rule 1 with the token `Vecdsl`, `.`, then `program` or `of`), and of `program(` and `of(` without a receiver
when the file imports them statically (`import static org.ftn.vecdsl.vdbc.embedded.Vecdsl.program;`, `...Vecdsl.of;` or
`...Vecdsl.*;`). The helper's import satisfies rule 2; the guard applies (section 10).

`execute(text, ...)`, the one-shot form of VDBC 6.3 item 6, and `prepareIr` are not detected in version 2 (a next step;
the content guard would make `execute` as safe as `prepare`).

## 3. Values

The fragment's value is what the host program passes to `prepare` at run time:

| host | literal | value |
|---|---|---|
| Python | `'`, `"`, triple-quoted, prefixes `u`, `f` | escapes of the Python reference (`\\ \' \" \a \b \f \n \r \t \v \ooo \xhh \N{name} \uXXXX \UXXXXXXXX`, a backslash before a line break removes both, any other backslash is kept); `f`: `{{` and `}}` are single braces, a replacement field is an interpolation |
| Python | `r`, `rf`, `fr` | the characters as written |
| TypeScript, JavaScript | `'`, `"` | escapes of ECMAScript (`\b \f \n \r \t \v \0 \xHH \uHHHH \u{H...}`, a line continuation removes the backslash and the line break, any other `\c` is `c`) |
| TypeScript, JavaScript | template | the cooked value: the same escapes, line breaks CR LF and CR as LF, `${...}` an interpolation |
| Java | `"` | escapes of JLS 3.10.7 (`\b \s \t \n \f \r \" \' \\`, octal `\0` to `\377`) and Unicode escapes `\uXXXX` |
| Java | text block | JLS 3.10.6: line breaks as LF, incidental whitespace removed (`String.stripIndent`: the smallest indentation of the non-blank content lines and of the closing line when it holds only whitespace; trailing whitespace of every line removed), then the escapes, `\<line break>` removing both and `\s` a space |

Line breaks of a Python literal are LF in the value because Python reads source with universal newlines. The editor
has no Unicode name table: it resolves the common names of `\N{...}` and turns any other into U+FFFD, one UTF-16 unit
like most named characters, so positions are unchanged and only that character of the text differs from vecdsl-lint's.

## 4. Interpolation and concatenation

The value of a fragment must be fixed text, because VDBC binds values with `$name` parameters at execution and never
splices them into program text (VDBC 6.4 Binding, item 7; 10). Two host constructs break that rule:

- **Interpolation**: a Python f-string replacement field `{expr}`, a template's `${expr}`. The fragment is still
  checked: each interpolation is replaced by the **placeholder** `$_interpN` (N counting from 1 in the fragment), a
  parameter reference, so that the rest of the program parses where values stand. Every diagnostic of the toolchain
  that begins inside a placeholder is dropped, and each interpolation is reported as `VL001` "use a $parameter instead
  of interpolation". This is the counterpart of the advice against building SQL with string formatting. Inside a
  `vecdsl` tagged template an interpolation is not text: the tag binds it as a parameter (section 9), so an
  interpolation in a value position gets no finding, and one anywhere else is `VL001` as an error, because the tag
  refuses it when it runs. The placeholders and the dropped diagnostics are the same.
- **Concatenation and formatting**: a literal that is an operand of `+` (Python, TypeScript, JavaScript, Java), of
  Python `%`, or the receiver of Python `.format(...)` or Java `.formatted(...)`. Its value is not the program that runs,
  so the fragment is not checked; it is reported once as `VL003` "the program is assembled at run time; write it as one
  literal and bind values with $parameters". Python implicit concatenation is not concatenation in this sense
  (section 1).

## 5. Position mapping

All positions are those of `vecdsl check` and of the Language Server Protocol: lines are counted from the line
breaks LF, CR LF and CR; columns and offsets count UTF-16 code units. Output (text, JSON, SARIF, the editor) uses
1-based lines and columns, the LSP its 0-based ones. The toolchain reports a fragment position as line and column of the
fragment text, whose lines Xtext counts at LF; the tools turn it into a fragment offset first.

**Map.** For a fragment of text length n, the map gives for each offset i in 0..n the host offset `start(i)` of the
first host character that produced fragment unit i, and `start(n)` = the offset of the closing delimiter of the last
literal piece. So:

- an ordinary character maps one to one;
- an escape (`\n`, `é`, `\N{BULLET}`) maps to its backslash; a surrogate pair from `\U0001F600` maps both units
  to the backslash;
- a CR LF pair read as one LF maps to the CR;
- removed host text (a Java text block's incidental indentation, a line continuation, the closing quote and the
  opening quote between two implicitly concatenated Python literals) has no fragment unit; the next unit maps to the
  next host character that produced text;
- a placeholder maps all its units to the `{` or `$` that opens the interpolation.

Indentation inside Python triple-quoted strings is part of the value and therefore maps one to one: a diagnostic in
column 5 of the fragment's third line is in the host column where that character stands. In a Java text block the
stripped indentation is not in the value, so fragment column 1 maps to the column after the incidental indentation.

A diagnostic range [a, b) of the fragment maps to [start(a), end(b)), where end(b) is the host offset just after the
last host character of unit b-1 (start(b) for an empty range). An LSP range end that falls on the line break that ends
a fragment line maps to the host line break, not into the next host line.

**Canonical form for fixtures.** A map is written as runs `[fragmentOffset, hostLine, hostColumn, length]` (1-based
host line and column): maximal sequences of units i, i+1, ... that map to consecutive host columns of one host line.
Both implementations compute the runs and compare them with the fixture.

## 6. Findings of the tools themselves

| code | severity | when |
|---|---|---|
| `VL000` | warning | the host file cannot be read (not UTF-8) or not lexed (an unterminated comment, a Python syntax error); its fragments are not checked. vecdsl-lint parses Python files with `ast`, so any syntax error of the file is `VL000`; the editor tokenizes and checks the fragments of a file that is being edited |
| `VL001` | warning | an interpolation in a fragment (section 4), at the interpolation; in a `vecdsl` tagged template only an interpolation outside a value position, and then an error (section 9) |
| `VL002` | warning | a `language=vecdsl` marker that applies to no text literal (section 2.1), at the marker |
| `VL003` | warning | a fragment assembled at run time (section 4), at the literal |
| `VL004` | (tag only) | raised by the tag when it runs, never by the tools: an interpolated value without a vecDSL parameter type, or one whose type changed at the same call site (section 9.3) |

Everything else comes from the toolchain, with its own code and message: syntax (`org.eclipse.xtext.diagnostics.Diagnostic.Syntax`),
linking (`...Diagnostic.Linking`) and the validator's codes (`wf.recall.one`, `t.vf.ambiguous`, ...), as `vecdsl check`
prints them. With a target (`vecdsl-lint --target`, the editor's script `targets [...]`) the capability findings join:
`VC001` (a construct unsupported on the target), `VC002` (generation pending), `VC003` (a value the target's generator
refuses, for the host's own generator), `VC004` (the program's `targets` list excludes the target), as `prepare` reports
them (VDBC 6.4).

### 6.1 Suppression

A comment whose text contains `vecdsl-lint: ignore` (case-insensitive, any whitespace after the colon, not part of a
longer word such as `ignored` or `my-vecdsl-lint`; a reason may follow) suppresses every fragment whose literal
**begins on the same line**: such a fragment is still detected (and highlighted by the editor), but it is not checked,
and neither its toolchain findings nor its `VL001` and `VL003` are reported. A comment on the line before does not
apply; `VL000` and `VL002` are not fragment findings and are never suppressed. The use is a program that is wrong on
purpose, for example the negative test of `VP000` in `vdbc-tck/tools/python_adapter.py`:

```python
attempt("VP000", lambda: duck.prepare("script broken\nx: drop\n"))  # vecdsl-lint: ignore (broken on purpose)
```

vecdsl-lint counts suppressed fragments (`, 1 suppressed` at the end of the summary line when there are any;
`suppressed` in the JSON report's fragments and summary) and lists them with `--list` as
`(vecdsl-lint: ignore, not checked)`; the editor publishes no diagnostics for them. The shared fixtures
`suppressed.py`, `suppressed.ts` and `Suppressed.java` (section 7) carry a fragment's `"suppressed": true`.

Each fragment is checked **alone**, in a resource set of its own, as `prepare` and `vecdsl check` load a program: a
fragment that queries a collection declared in another fragment or in a `.vecDSL` file gets the linking error that
`prepare` would raise (VDBC 6.3, item 7).

## 7. Shared fixtures

`fixtures/embedding/<host>/<name>.<ext>` is a host file; `<name>.<ext>.expected.json` next to it holds:

```json
{
  "host": "python",
  "fragments": [
    {"form": "marker", "start": [3, 11], "end": [9, 4], "text": "script a ...", "checked": true,
     "interpolations": [[5, 20]], "runs": [[0, 4, 1, 18], ...]}
  ],
  "findings": [{"code": "VL002", "line": 12, "column": 1}]
}
```

`start` and `end` are the host positions (1-based line and UTF-16 column) of the literal's first and last character
(the opening and the closing delimiter, a prefix included); `checked` is false for a `VL003` fragment;
`interpolations` holds the host position of each `VL001`. The fixtures cover every form in every host, escapes, CR LF
files (the `*-crlf.*` files are stored with CR LF line breaks and `.gitattributes` keeps them so), non-BMP characters,
Java text block indentation, f-strings and templates with nested braces and quotes, and the false-positive cases (an
SQL `prepare`, a file that does not import VDBC, a parenthesized argument, a marker on a statement without a literal).

## 8. The editor

- **Highlighting** (TextMate injection grammars of `vscode-vecdsl/syntaxes/`): the marker form and the tag. A
  TextMate grammar sees one line at a time and no imports, so the `call` form is highlighted only when the literal's
  first line shows the content guard (`prepare("""script ...`); a program whose `script` starts on the line after the
  opening quote gets diagnostics but no highlighting. Python, TypeScript, JavaScript (and their React variants) and
  Java are injected.
- **Diagnostics**: the extension finds the fragments of every open host document with this document's rules, sends
  each fragment to vecdsl-lsp as a document of its own under the scheme `vecdsl-embedded`, takes the diagnostics the
  server publishes for it and maps them to the host document. The server sees each fragment alone (it is opened,
  checked and closed before the next one), which gives the isolation of section 6. Hover and completion are forwarded
  the same way, one request at a time.

## 9. The vecdsl tag (version 2)

`@vecdsl/tag` (`vdbc-typescript/tag/`) is the tag function of section 2.2. An interpolation `${x}` is a **bound
parameter**, never text: the tag never splices a value into a program, so the program the toolchain prepares is the
template's text with a parameter reference where each interpolation stands, whatever the values are (VDBC 6.4 Binding,
item 7; VDBC 10, item 3).

### 9.1 Rewriting

1. Each interpolation becomes a **slot**, a generated parameter `$__pN` (N from 1; a number the program text already
   uses as a word is skipped), written where the `${...}` stood.
2. Each slot is declared `param __pN : <type> ` immediately before the first statement, on that statement's line, so
   every line of the program keeps its number (columns shift on that one line only).
3. The value of each slot is bound when the program is prepared: `Program.prepare(connection)` is
   `connection.prepare(program.text)` followed by `bindAll(program.bindings)`, and the core checks the values as for
   any binding (VB001, VB002, VB005). `program.text` is accepted unchanged by `Connection.prepare` and the detached
   `prepare(text, target)`; prepared that way, the slots are unbound (VB003 at execution).
4. The same object (reference identity: an array, a typed array, an object) interpolated more than once is one slot;
   equal primitives are not merged, so the slot structure does not depend on the values.
5. Explicit `$name` references of the template, with their own `param` declarations, stay as written and are bound
   later on the prepared statement.
6. The program text is cached per template strings array (one per call site, ECMAScript 13.2.8.3) and per shape (which
   interpolations share a slot and their types). A call site that keeps its types produces the same text, and so the
   same IR and IR hash, at every call; the core's module cache hits from the second call on.

### 9.2 Value positions

A parameter reference is a `Literal` of the grammar (rule `ParamRef`). An interpolation is allowed exactly where the
grammar takes a `Literal`; the tag decides this lexically, on the token before the interpolation and a small state:

| the token before | allowed when |
|---|---|
| a comparison or text operator (`eq` ... `contains_all`, `match` ... `contains_text`) | inside a filter (`where`, or a boost's `when`, or the condition of `within F ( ... )`), and not after `length` (an INT) |
| `vector`, `sparse_vector`, `multi_vector`, `text`, `id`, `image` | the token before it is `query` |
| `as-of`, `single-prompt`, `grouped-task`, `from-param`, `target`, `context`, `vs`, `example`, `origin`, `scale`, `between` | always |
| `to` | after `between` |
| `offset` | inside a `decay` clause |
| `default` | in a field declaration |
| `=` | always, except `<kind>-limit NAME TYPE =` (an INT) |
| `[` or `,` | inside a list in a value position, or the list of `ids`, `positive`, `negative` |
| `:` | inside a record literal (`values [ { ... } ]`, `set { ... }`) |

Anywhere else the interpolation is refused with `VL001` when the tag runs (a `TagError` with the interpolation's index,
line and column in the template): a name or reference (a collection, a field, a label), a keyword, a clause the grammar
takes as an INT (`top`, `limit`, `dim`, ...), the inside of a string literal or a comment, a position joined to a name
character (`a${x}`, `$${x}`, `${x}.f`), and the program header (`script`, `version`, `param` defaults, ...: literals only).
There is no escape that splices text. The rules are checked against the parser: `vdbc-typescript/tag/tools/oracle.mjs`
replaces every token, signed number and list of the repository's programs (35 distinct programs, 28,166 positions) by
`$p` and compares the parser's verdict with the rules'; they agree on every position. One case per context is kept as
`fixtures/tag/positions.json`, the golden file of the tag's tests, vecdsl-lint's port (`src/vecdsl_lint/tag.py`) and the
extension (`vscode-vecdsl/src/embedded/tagPositions.ts`, the tag package's file byte for byte).

### 9.3 Types of slots

The type of a slot is the `EParamType` of VDBC 6.4's TypeScript column, read backwards: `boolean` bool, `string` text,
`bigint` int, `number` float, `number[]` and `Float32Array` vector, `number[][]` multi_vector, `string[]` string_list,
an array of plain objects records, `{indices, values}` sparse_vector, another plain object json. A value without a type
(`null`, `undefined`, an empty or mixed array, a class instance, a function) is `VL004`; `vecdsl.int(3)`,
`vecdsl.json(null)` and the other wrappers give the type explicitly. A slot whose type differs from the one the same call
site had at its first call is `VL004` too, since the program, and its IR hash, would change.

### 9.4 The tools

vecdsl-lint and the editor check a tag fragment as section 4 says, with the placeholders, and report `VL001` (an error)
only for the interpolations section 9.2 refuses, at the `$` of their `${`. An interpolation in a value position gets no
finding. A diagnostic of the toolchain maps back through `Program.locate(diagnostic)` at run time (the template chunk
and offset, or the interpolation) and through the position map of section 5 in the tools.

## 10. The Java helper (version 2)

Java has no tagged templates (string templates were a preview in JDK 21 and 22 and were withdrawn), so
`org.ftn.vecdsl.vdbc.embedded.Vecdsl` (`vdbc-java/embedded/`) takes a program as a text block with `$name` parameters
declared in the program and binds values by name: `Vecdsl.program("""...""").bind("q", vector).prepare(connection)`,
`Vecdsl.of(text, Map.of("q", vector))`. The text is prepared unchanged, so what the tools check in the source is the
program the toolchain sees, byte for byte. The tools find the literal by the call itself (section 2.3): an annotation
cannot stand on an expression in Java, and the call states the intent as the tag does. The helper's `Program` is
immutable (`bind` returns a new one) and its `toString()` shows the bound names, never the values (VDBC 13, item 3).
Highlighting: a text block's content starts on the next line, so the call form is not highlighted (section 8); a
`/* language=vecdsl */` marker before the text block highlights it.
