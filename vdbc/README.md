# VDBC, the driver interface

VDBC (Vector Database Connectivity) runs vecDSL programs from an application. It is for vecDSL what JDBC is for SQL: one
interface in Python, TypeScript and Java, and one driver for each engine.

To use it, start here:

| language | page |
|---|---|
| Python | [vdbc-python/core](../vdbc-python/core/README.md) |
| TypeScript | [vdbc-typescript/core](../vdbc-typescript/core/README.md) |
| Java | [vdbc-java](../vdbc-java/README.md) |

You do not need VDBC to use vecDSL: [the editors and the command line](../docs/editors.md) generate code that runs without it.

This folder holds the definition of the interface, for people who write a driver or work on vecDSL:

| file | content |
|---|---|
| [SPEC.md](SPEC.md) | the specification |
| [api](api) | the interface as declarations for the three languages |
| [COMPATIBILITY.md](COMPATIBILITY.md) | what may change between versions |
| [DECISIONS.md](DECISIONS.md) | why the interface is as it is |
| [BUILDERS.md](BUILDERS.md) | the design of the builders |
| [TRACEABILITY.md](TRACEABILITY.md) | which test checks which section |
| [ARCHITECTURE-METRICS.md](ARCHITECTURE-METRICS.md) | measurements of the drivers |
| [REFERENCES.md](REFERENCES.md) | the sources that the specification names |

[docs/internals](../docs/internals/README.md) explains the short references in these files, such as `D7` or `T-EXEC-5`.
