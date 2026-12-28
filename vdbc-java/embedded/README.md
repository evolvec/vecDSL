# vecdsl-embedded for Java

Keeps a vecDSL program and its values together in Java code. The program is a text block, and values are bound by name.

```java
import org.ftn.vecdsl.vdbc.embedded.Vecdsl;

static final Vecdsl.Program SIMILAR = Vecdsl.program("""
    script catalog
    targets [ duckdb ]
    param q : vector
    param maxPrice : float
    createProducts: create collection products {
        primary id
        field id type int
        field price type float
        vector-field embedding type float_vector dim 4 metric cosine
    } if-not-exists
    similar: vector-search in products top 3 query vector $q using embedding
        output [price] where price lte $maxPrice
    """);

try (Connection connection = Registry.get().connect("vecdsl:duckdb::memory:");
     PreparedStatement statement = SIMILAR.bind("q", vector).bind("maxPrice", 60.0).prepare(connection)) {
    ExecutionResult result = statement.execute();
}
```

| call | does |
|---|---|
| `Vecdsl.program(text)` | a program without values |
| `program.bind(name, value)` | a new program with this value; the name is written without `$` |
| `program.prepare(connection)` | checks the program and binds the values |
| `program.execute(connection)` | does everything in one step |
| `program.check(engine)` | checks the program without a connection |

A program does not change, so threads can share one constant. Build the package with `bash vdbc-java/embedded/check.sh`;
[vdbc-java/README.md](../README.md) shows how to build the rest.
