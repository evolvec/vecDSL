# The language

vecDSL 2.0 implements version 1.1 of the language. To learn it, start with the [examples](../examples/README.md) and the
[sample programs](../org.ftn.vecDSL.tests/samples). These pages are for looking things up:

| page | answers |
|---|---|
| [GRAMMAR.md](GRAMMAR.md) | How do I write it? Every statement and clause |
| [SEMANTICS.md](SEMANTICS.md) | What does it mean? |
| [TARGET-DEFINED.md](TARGET-DEFINED.md) | What can differ between engines, and how do I avoid it? |
| [KEYWORDS.txt](KEYWORDS.txt) | Which words can I not use as names? |
| [CHANGELOG.md](CHANGELOG.md) | What changed between the versions? |
| [VERSIONING.md](VERSIONING.md) | What may change, and how do I propose a change? |

## The parts of a program

A program starts with `script` and a name. After that come, in this order:

| part | example |
|---|---|
| the engines it is written for (optional) | `targets [duckdb, qdrant]` |
| parameters (optional) | `param q : vector` |
| statements | `create collection ...`, `insert into ...`, `nearest: vector-search in ...` |

A statement can have a label (`nearest:`), under which you find its result. Statements run from top to bottom, and each one
sees the effect of those before it. Comments start with `//`.

## For tools

| file | is |
|---|---|
| [VecDSL-1.1.xtext](VecDSL-1.1.xtext) | the grammar in Xtext's notation |
| [ir/vecdsl-ir-1.1.schema.json](ir/vecdsl-ir-1.1.schema.json) | the JSON Schema of a program as data; `vecdsl ir program.vecDSL` writes this form |
| [METAMODEL.md](METAMODEL.md) | the classes behind the grammar |
| [conformance](conformance) | programs with their JSON form, to test another implementation |
| [negative](negative) | programs that must be refused |

[docs/internals/specification.md](../docs/internals/specification.md) says how these files are made and checked.
