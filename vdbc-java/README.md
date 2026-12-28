# vecDSL for Java

Runs vecDSL programs from Java. A program is prepared, which checks it for the engine, then you bind values and execute it.
This interface is called VDBC and works the same way in Python and TypeScript. You need a JDK 21 or later, not only a
runtime, because generated code is compiled in memory.

## Build it

The Java packages are not on Maven Central yet. Build them from a clone of this repository. You need Maven 3.9 and, on
Windows, Git Bash:

```bash
bash ci/run_all.sh build-cli                 # vecdsl-cli/target/vecdsl-cli.jar
bash vdbc-java/core/check.sh --no-tests      # the core
bash ci/run_all.sh tests java-drivers        # DuckDB and LanceDB, with the engines' own libraries
```

## Example

```java
import org.ftn.vecdsl.vdbc.Connection;
import org.ftn.vecdsl.vdbc.Hit;
import org.ftn.vecdsl.vdbc.PreparedStatement;
import org.ftn.vecdsl.vdbc.Registry;

/** Create a collection, store two books and find the one closest to a query vector. */
public class FirstSearch {
    private static final String PROGRAM = """
        script bookshop
        param q : vector

        create collection books {
            primary id
            field id type int
            field title type varchar
            vector-field embedding type float_vector dim 3 metric cosine
        }

        insert into books values [
            { id: 1, title: "Vector search in practice", embedding: [0.9, 0.1, 0.0] },
            { id: 2, title: "Graph databases",           embedding: [0.6, 0.7, 0.1] }
        ] wait

        nearest: vector-search in books top 2 query vector $q using embedding output [title]
        """;

    public static void main(String[] args) {
        try (Connection connection = Registry.get().connect("vecdsl:duckdb::memory:")) {
            PreparedStatement statement = connection.prepare(PROGRAM);
            statement.bind("q", new float[] {1.0f, 0.0f, 0.0f});
            for (Hit hit : statement.execute().get("nearest").rows()) {
                System.out.printf(java.util.Locale.ROOT, "%.3f %s%n", hit.score(), hit.fields().get("title"));
            }
        }
    }
}
```

Run it from the root of the clone; on Windows write `;` instead of `:` between the jars:

```bash
CP=$(bash vdbc-java/drivers/check.sh --classpath duckdb | tail -n 1)
java -cp "vdbc-java/core/target/vecdsl-driver-0.1.0.jar:vecdsl-cli/target/vecdsl-cli.jar:$CP" examples/java/FirstSearch.java
```

```
0.994 Vector search in practice
0.647 Graph databases
```

## What you need most often

| task | call |
|---|---|
| connect | `Registry.get().connect("vecdsl:<engine>:<address>")` |
| set a value | `statement.bind("name", value)`; a vector is a `float[]` |
| run everything | `statement.execute()` |
| run one statement | `statement.execute("label")` |
| read the rows of a search | `result.get("label").rows()` |

Errors are `VdbcException`, which is unchecked. [docs/errors.md](../docs/errors.md) explains the codes.

## More

- [drivers](drivers/README.md): the address and the options of each engine
- [embedded](embedded/README.md): programs as text blocks with bound parameters
- [docs/internals/drivers.md](../docs/internals/drivers.md): working on these packages
