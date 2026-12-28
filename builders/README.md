# Builders

Write a vecDSL program as typed code instead of text. The compiler or type checker then finds misspelled options, and a
program can be put together from parts. A program from a builder is checked and run like any other.

| language | page |
|---|---|
| Python | [python/README.md](python/README.md) |
| TypeScript | [typescript/README.md](typescript/README.md) |
| Java | [java/README.md](java/README.md) |

If a program is fixed, a `.vecDSL` file or a text in your code is easier to read. Each language has a `quickstart` and the
sample programs as builder code in its folder `examples`.

The builders are generated from the grammar. [docs/internals/tools.md](../docs/internals/tools.md) says how, and
[NAMING.md](NAMING.md) lists the name of every element in the three languages.
