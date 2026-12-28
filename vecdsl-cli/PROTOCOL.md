# The `vecdsl serve` protocol

`vecdsl serve` is the toolchain process of a VDBC core that is not written in Java. It parses, links and validates a
vecDSL program, writes its IR, explains its statements for a target and generates its module for a target and a host
language, the same work `vecdsl check`, `vecdsl ir`, `vecdsl explain` and `vecdsl gen` do, in one long-running JVM.
This document is enough to write a client in any language. A reference client in Python is
`tools/serve_client.py` (standard library only).

Contents: 1 starting the process, 2 framing, 3 methods (`initialize`, `prepare`, `coverage`, `shutdown`), 4 errors,
5 canonical JSON and the IR hash, 6 the manifest, 7 refusals, 8 one request at a time, 9 exit and restart.

## 1. Starting the process

```
java -jar vecdsl-cli.jar serve          # or: bin/vecdsl.sh serve, bin\vecdsl.cmd serve
```

`serve` takes no options. It needs Java 21 or later, as every command of the jar. On Java 24 and later start it as the
launchers in `bin/` do, with `--sun-misc-unsafe-memory-access=allow` before `-jar`, so that the JVM's warning about
Guice does not appear on standard error at all (it never appears on standard output).

The process reads requests from standard input and writes responses to standard output. Standard error carries a log
line per request (section 8) and anything the runtime prints; a client should read it (or redirect it to a file) so
that the pipe does not fill. The first request may take a few seconds while the toolchain builds its injector and
reads the coverage index; send `initialize` first and use its response as the sign that the process is ready.

## 2. Framing

- JSON-RPC 2.0 ([specification](https://www.jsonrpc.org/specification)), one JSON object per line, UTF-8. There is no
  `Content-Length` header (unlike the language server).
- A line ends with LF or CRLF; both are accepted on input. Responses end with LF. A JSON text never contains a raw line
  break (inside strings they are escaped as `\n`), so one line is one message.
- A blank line is skipped.
- A request has `"jsonrpc": "2.0"`, a `method` (string), optional `params` (an object) and an `id` (string, number or
  null). The response echoes the `id` as it was written.
- A message without an `id` member is a notification: it is processed and gets no response.
- Responses come in request order. Nothing but responses is ever written to standard output.
- Batches (a JSON array of requests) are not supported; an array gets an "Invalid Request" error.

## 3. Methods

### `initialize`

No parameters (any `params` are ignored). Warms the toolchain and describes it.

| field | type | meaning |
|---|---|---|
| `protocol` | string | the version of this protocol, `"1"` |
| `toolchain` | string | the vecdsl-cli version, as `vecdsl version` prints it (for a module cache key) |
| `build` | string | the build identity: `sha256:` and the SHA-256 (lower-case hex) of the jar the process runs from; two builds of one version differ in it (a changed generator or runtime template), so a module cache keys on it beside `toolchain`. From class folders (an IDE or test run) the hash is taken over the files of the class folders in path order |
| `language` | string | the vecDSL language version the toolchain implements, `"1.1"` |
| `ir.writes` | string[] | the IR versions `prepare` writes, `["1.1"]` |
| `ir.reads` | string[] | the IR versions `prepare` accepts as `ir`, `["1.0", "1.1"]` (specification 1.1 reads every IR of its line) |
| `hosts` | string[] | `["python", "typescript", "java"]` |
| `targets` | object[] | the 14 targets in the toolchain's order: `id` (vendor id) and `coverageSha256` (SHA-256, lower-case hex, of the target's coverage index file `org/ftn/vecDSL/coverage/index/<id>.json` as the runtime bundle carries it) |
| `methods` | string[] | the methods this process serves |

Request and response (targets shortened):

```
{"jsonrpc":"2.0","id":1,"method":"initialize"}
{"jsonrpc":"2.0","id":1,"result":{"protocol":"1","toolchain":"0.1.0","build":"sha256:5c1e09a2...","language":"1.1","ir":{"writes":["1.1"],"reads":["1.0","1.1"]},"hosts":["python","typescript","java"],"targets":[{"id":"milvus","coverageSha256":"13e3dc82..."},{"id":"lancedb","coverageSha256":"c72fb615..."},{"id":"duckdb","coverageSha256":"cc96d353..."}],"methods":["initialize","prepare","coverage","shutdown"]}}
```

### `prepare`

Checks one program for one target and, with a host, generates its module.

Parameters:

| parameter | type | meaning |
|---|---|---|
| `text` | string | the program text; give exactly one of `text` and `ir` |
| `ir` | object | an IR document (of a version in `ir.reads`) instead of text; see "A program given as IR" below |
| `uri` | string, optional | the program's URI; when it ends in `.vecDSL` it names the program's resource, and it is echoed in the result |
| `target` | string | one of the 14 target ids of `initialize` |
| `host` | string, optional | `python`, `typescript` or `java` (`py` and `ts` are accepted too); without it nothing is generated |
| `generate` | boolean, optional | default false; true returns the module (needs `host`) |

Every request loads its program in a resource set of its own, so no program of an earlier request is in its scope. A
program can reference only what it declares itself: a reference to a collection declared in another file, which the
language server and the Eclipse editor resolve through their workspace index, is a linking error here, as it is in
`vecdsl check` and `vecdsl gen`, which also load each program alone.

Result:

| field | type | meaning |
|---|---|---|
| `uri` | string or null | the `uri` parameter |
| `target`, `host` | string, string or null | the target and the host as the generators name it |
| `admitted` | boolean | whether the program's `targets [...]` line admits the target (no line admits every target), as `vecdsl gen` decides; a word of the line that is not a vendor id (the error `wf.targets.unknown`) excludes nothing, so a line of such words only admits every target |
| `diagnostics` | object[] | the issues of `vecdsl check` for the program with `targets [t]`: the validator's (syntax, linking, validation), then the coverage warnings `vecdsl.coverage.unsupported` for the target; each `severity` (`error`, `warning`), `code`, `message`, `line`, `column` (1-based), the objects of `vecdsl check --json` |
| `ir` | object or null | the IR document `vecdsl ir` writes; null when the program has an error |
| `irHash` | string or null | the IR hash (section 5), what `vecdsl ir --hash` prints; null when the program has an error |
| `statements` | object[] | per top-level statement, what `vecdsl explain --target t --json` reports in its `statements` member: `label` (`#n` for an unlabeled statement), `statement` (its class row), `line`, `constructs` with each construct's row for the target (`status`, `generationPending`, `reason`, calls, reference); empty when the program has an error |
| `refusals` | object[] or null | one entry per refusal the generator reports for the generated module, each with the place of its call (section 7); null when nothing was generated (no host, an error, or a target that is not admitted) |
| `module` | object, only with `generate` | present when `generate` is true, the program has no error and the target is admitted |
| `module.files` | object[] | the files `vecdsl gen --target t --lang h` writes, in the order written: `path` (relative to the output folder, with `/`, beginning with the vendor id) and `content` (the text; the bytes on disk are its UTF-8 encoding) |
| `module.manifest` | object | the manifest of the files (section 6) |
| `text` | string, only for `ir` | the program text the IR was turned into (the lines and columns of `diagnostics` and `statements` refer to it) |

A refusal entry has `statement` (the label, `#n` for an unlabeled statement, or null when the call lies outside every
statement's code, which this version never reports; section 7), `index` (0-based position among the top-level
statements, or null), `vendor`, `feature`,
`message` (the text the runtime raises: `<feature> is not supported for target <vendor>`), `path` and `line` (1-based)
of the call in `module.files`.

The targets check happens only in `admitted`; no diagnostic is added for a target the program excludes. A core
reports `VC004` from `admitted`, `VC001` from the `vecdsl.coverage.unsupported` warnings and `VC003` from `refusals`.
The coverage warnings of every target, `duckdb` included, are those `vecdsl check` reports for the program with
`targets [t]` (since specification 1.1 `duckdb` is a vendor id; a word that is no vendor id gets the error
`wf.targets.unknown`).

Request and response for the program below (IR, statements and file contents shortened):

```
script tiny
targets [ lancedb, redis ]
connectLocal: create connection local uri "redis://127.0.0.1:6379" password env("VECDSL_REDIS_PASSWORD")
createItems: create collection items { primary id field id type int vector-field embedding type float_vector dim 4 metric cosine } if-not-exists
```

```
{"jsonrpc":"2.0","id":2,"method":"prepare","params":{"text":"script tiny\ntargets [ lancedb, redis ]\n...","uri":"file:///work/tiny.vecDSL","target":"lancedb","host":"python","generate":true}}
{"jsonrpc":"2.0","id":2,"result":{"uri":"file:///work/tiny.vecDSL","target":"lancedb","host":"python","admitted":true,"diagnostics":[],"ir":{"vecdsl-ir":"1.1","program":{...},"spans":{...},"literals":{...}},"irHash":"9f47f8fa01573c3d5de55d1f8d1859f32f632512c3d975de96ff89f49f620b10","statements":[{"label":"connectLocal","statement":"Method Create","line":3,"constructs":[{"construct":"Method Create","vendors":[{"vendor":"lancedb","label":"native","row":"Method Create","status":"native","generationPending":false,...}]},...]},{"label":"createItems",...}],"refusals":[{"statement":"connectLocal","index":0,"vendor":"lancedb","feature":"credentials; an embedded library has no users or authentication (access is the file system's)","message":"credentials; an embedded library has no users or authentication (access is the file system's) is not supported for target lancedb","path":"lancedb/python/tiny.py","line":33}],"module":{"files":[{"path":"lancedb/README.md","content":"# LanceDB: embedded deployment\n..."},{"path":"lancedb/python/requirements.txt","content":"lancedb>=0.41.0,<0.42\n"},{"path":"lancedb/python/tiny.py","content":"\"\"\"Generated by vecDSL from script tiny.\n..."},{"path":"lancedb/python/vecdsl_lancedb_runtime.py","content":"..."}],"manifest":{"irHash":"9f47f8fa...","target":"lancedb","lang":"python","language":"1.1","toolchain":"0.1.0","files":[{"path":"lancedb/README.md","sha256":"40d8b402..."},{"path":"lancedb/python/requirements.txt","sha256":"f1ec48c0..."},{"path":"lancedb/python/tiny.py","sha256":"d0b6cfc0..."},{"path":"lancedb/python/vecdsl_lancedb_runtime.py","sha256":"dcbeff43..."}]}}}}
```

The same program for `qdrant`, which its targets line excludes, without a host:

```
{"jsonrpc":"2.0","id":3,"method":"prepare","params":{"text":"script tiny\n...","target":"qdrant"}}
{"jsonrpc":"2.0","id":3,"result":{"uri":null,"target":"qdrant","host":null,"admitted":false,"diagnostics":[],"ir":{...},"irHash":"9f47f8fa...","statements":[...],"refusals":null}}
```

A program with an error answers with a result, not a JSON-RPC error; the error is a diagnostic:

```
{"jsonrpc":"2.0","id":4,"method":"prepare","params":{"text":"script broken\nx: drop\n","target":"qdrant","host":"python"}}
{"jsonrpc":"2.0","id":4,"result":{"uri":null,"target":"qdrant","host":"python","admitted":true,"diagnostics":[{"severity":"error","code":"org.eclipse.xtext.diagnostics.Diagnostic.Syntax","message":"no viable alternative at input '<EOF>'","line":2,"column":8}],"ir":null,"irHash":null,"statements":[],"refusals":null}}
```

**A program given as IR.** With `ir` instead of `text`, the toolchain rebuilds the model from the IR, writes it as
program text with the language's serializer (every attribute the IR declares is written, defaults included, so that
"is this clause written" reads the same) and then prepares that text. The result carries the text in `text`; its
`irHash` equals the hash of the text the IR was written from, and its `ir` has the same `program` member (its `spans`
are those of the new text). The IR may be of any version in `ir.reads`: an IR 1.0 document is read as it is (vecDSL
1.1 changed no IR rule), and the answer carries the IR 1.1 document of the same program. An IR document that cannot be
read (a version not in `ir.reads`, a 1.0 document that names `duckdb`, missing members, a diagnostics document) is an
"Invalid params" error.

### `coverage`

The coverage index rows of one target, as `vecdsl coverage --target <t> --json` prints them.

| parameter | type | meaning |
|---|---|---|
| `target` | string | a target id |

Result: `target`, `coverageSha256` (as in `initialize`) and `rows`, each `vendor`, `construct`, `cell`, `status`,
`pending`, `reason`, `python`, `typescript`, `java`, `reference`, `notes`.

```
{"jsonrpc":"2.0","id":5,"method":"coverage","params":{"target":"lancedb"}}
{"jsonrpc":"2.0","id":5,"result":{"target":"lancedb","coverageSha256":"c72fb615...","rows":[{"vendor":"lancedb","construct":"Method Alter","cell":"native","status":"native","pending":"none","reason":"...","python":"...","typescript":"...","java":"...","reference":"...","notes":"..."},...]}}
```

### `shutdown`

No parameters. Answers `null`, then the process ends with exit status 0 without reading further input.

```
{"jsonrpc":"2.0","id":7,"method":"shutdown"}
{"jsonrpc":"2.0","id":7,"result":null}
```

The process also ends, with exit status 0, at the end of its input (when the client closes standard input).

## 4. Errors

An error response is `{"jsonrpc":"2.0","id":<id>,"error":{"code":<number>,"message":<string>[,"data":{...}]}}`. The
process never ends because of a bad request.

| code | when | `id` | `data` |
|---|---|---|---|
| -32700 Parse error | the line is not JSON | null | none |
| -32600 Invalid Request | not an object (an array included), `jsonrpc` not `"2.0"`, `method` not a string, `id` neither string, number nor null | the request's id when it could be read, else null | none |
| -32601 Method not found | a method other than those of section 3 | the request's | none |
| -32602 Invalid params | `params` not an object, a missing or mistyped parameter, an unknown target or host, `generate` without `host`, both or neither of `text` and `ir`, an unreadable IR | the request's | none |
| -32000 Toolchain failure | a step of the toolchain failed (an exception in parsing, validation, the IR writer, explain or a generator) | the request's | `code`: `"VI000"`; `exception`: the Java class of the cause |

The message of a toolchain failure names the step, for example `Toolchain failure: generation for weaviate/python
failed: java.lang.IllegalArgumentException: ...`. A notification that fails gets no response either; the failure is in
the log.

## 5. Canonical JSON and the IR hash

The IR hash identifies a program up to layout: two texts that differ only in whitespace, comments or line ends have
the same IR body and the same hash. It is a module cache key part and the first field of the manifest.

**IR hash** = SHA-256, written as 64 lower-case hex digits, of the UTF-8 bytes of the canonical JSON of the IR
document's `program` member (not of the whole document: `spans` and `literals` record positions and literal texts).

**Canonical JSON** of a value:

- object: `{`, the members sorted by key, compared by Unicode code point (not by UTF-16 code unit; the two orders
  differ only for keys with characters above U+FFFF), each written as key `:` value, separated by `,`, then `}`;
  members keep their values, nothing is dropped;
- array: `[`, the items in order separated by `,`, then `]`;
- string: `"`, the characters as themselves except `"` written `\"`, `\` written `\\`, and the control characters
  U+0000 to U+001F, of which U+0008, U+0009, U+000A, U+000C and U+000D are written `\b`, `\t`, `\n`, `\f`, `\r` and the
  others `\u00XX` with lower-case hex digits; `/` and every character from U+007F on are written as themselves; then
  `"`;
- number: exactly as the IR writer writes it (copy the token of the IR text; do not reformat it). The IR writer prints
  integral values below 10^15 without a fraction and other values in the shortest form that reads back to the same
  double;
- `true`, `false`, `null`;
- no whitespace anywhere.

A client that reads the IR with a JSON parser that turns numbers into floating-point values can lose the writer's
form (`1.0E-7` would come back as `1e-07` in some languages). Keep number tokens as text, as `tools/serve_client.py`
does (`json.loads(text, parse_float=str_subclass, parse_int=str_subclass)`, then writes them back unchanged), or take
the hash from `prepare` or `vecdsl ir --hash`.

Example: the canonical JSON of `{"b": [1, 2.5], "a": {"y": null, "x": "é\n"}}` is
`{"a":{"x":"é\n","y":null},"b":[1,2.5]}` (with the two characters `\` `n` for the line break).

The commands and the server compute the hash with one function: `vecdsl ir <file> --hash` prints it, `prepare` returns
it, `vecdsl gen --manifest` writes it.

## 6. The manifest

`vecdsl gen <file> --target <t> --lang <h> -o <folder> --manifest` writes `<folder>/vecdsl-manifest.json` next to the
generated files; `prepare` with `generate` returns the same object in `module.manifest`. Without `--manifest`, `gen`
writes exactly what it wrote before. `--manifest` needs one target and one language and does not go with `--dry-run`.

| field | meaning |
|---|---|
| `irHash` | the IR hash of the program (section 5) |
| `target` | the target id |
| `lang` | the host language: `python`, `typescript` or `java` |
| `language` | the vecDSL language version, `"1.1"` |
| `toolchain` | the vecdsl-cli version that generated the files |
| `files` | one entry per written file, sorted by path: `path` (relative to the output folder, `/` separators) and `sha256` (of the file's bytes); the manifest itself is not listed |

The key a cache or an ahead-of-time directory matches is (`irHash`, `target`, `lang`, `toolchain`); a module whose
manifest differs in any of them is not the module of the program. Check the `sha256` of each file before loading it.
The manifest does not carry the build identity of `initialize` (`build`), so that `gen` writes the same bytes from
every build of a version; a module cache adds `build` to the four parts itself (the Python core keys its cache folder
on all five, [vdbc/SPEC.md](../vdbc/SPEC.md) 3.1, item 3). An ahead-of-time directory is matched on the four parts of its manifests.

## 7. Refusals

When a generator cannot map a statement for its target (a feature the target lacks, or a value it cannot take), it
writes into that statement's generated method a call of the runtime's refusal function, which raises at run time with
the message `<feature> is not supported for target <vendor>`. The generator reports each refusal where it decides it,
with the statement it belongs to, and `prepare` returns these reports for the generated module (whether or not
`generate` is set, when a host is given): one entry per refusal call, with the file and line of the call.

A refusal is decided in one of two places. The mapping of a statement to the target's code refuses the statement in
every host language. A host printer can also refuse a method the mapping produced, for that host only: the Milvus Java
printer refuses binary query vectors and per-request timeouts, which the Python and TypeScript printers write. The
refusals of a statement can therefore differ between hosts, and a core takes them from the module of its own host.

The generated code holds the calls in this form, the two arguments being string literals, so that a client can check
the entries against `module.files`:

| host | call | pattern (regular expression, one line) |
|---|---|---|
| Python | `rt.unsupported("vendor", "feature")` | `\brt\.unsupported\(\s*L\s*,\s*L\s*\)` |
| TypeScript | `return rt.unsupported("vendor", "feature");` | `\brt\.unsupported\(\s*L\s*,\s*L\s*\)` |
| Java | `throw unsupported("vendor", "feature");`, or with a qualified name such as `throw PineconeRuntime.unsupported(...)` | `\bthrow\s+(?:[A-Za-z_$][\w$]*\.)*unsupported\(\s*L\s*,\s*L\s*\)` |

where `L` is a string literal, `"(?:[^"\\]|\\.)*"` or `'(?:[^'\\]|\\.)*'`, unescaped as the host language unescapes it.
Every entry's `path` and `line` point at such a call, and every such call in a program file (a file that holds the
statements' methods, for example `lancedb/python/tiny.py`) has its entry. The runtime library the generator copies
next to the program (`vecdsl_<vendor>_runtime.py`, `vecdsl<Vendor>Runtime.ts`, `<Vendor>Runtime.java`) is not the
generator's code: its own run-time checks are not refusals and have no entry, even where they are written in the same
form (the LanceDB Java runtime does so for listing the tables of an object-store URI).

Every entry names its top-level statement (`statement` and `index`); the generators of this version report no refusal
outside a statement, so neither field is null.

## 8. One request at a time

The generators read their target and language selection from JVM system properties, so a JVM generates one program at
a time; generation runs under the same lock as in the language server. The server therefore serves one request at a
time, in the order the lines arrive: a client that sends several requests, from one thread or several, gets the
responses in that order, and a request waits for the ones before it. This is a limit of this version. A core that needs
parallel generation starts more processes.

Each request appears in the log on standard error as a pair of lines (`<time>` is the UTC time in ISO 8601), for
example:

```
vecdsl serve: <time> #12 prepare id=12 begin
vecdsl serve: <time> #12 prepare id=12 end 287 ms ok
```

The number after `#` counts the lines the server handled; the end line gives the time taken and the outcome. A
request's `end` line always comes before the next request's `begin` line.

Sizes: a prepare with `generate` of a large program returns several hundred kilobytes on one line (the IR and the
files); read lines without a length limit.

## 9. Exit and restart

A client detects that the process ended by the end of its standard output (a read returns end of file) or by the
process's exit status. A request that was sent and not answered when that happens has failed with the process; a VDBC
core reports it as `VI000`. To go on, start a new process, send `initialize`, and send the request again: requests do
not depend on each other, so a new process answers exactly as the old one would have. The process does not end on its
own except after `shutdown` or at the end of its input. Closing its standard input is a clean stop; killing it is safe
at any time (it writes no files).
