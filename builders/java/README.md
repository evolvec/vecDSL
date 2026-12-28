# vecDSL builder for Java

Write a vecDSL program as typed Java code. A missing part is a compile error. You need Java 21 or later. The package has no
dependencies and is built from this repository:

```bash
bash builders/java/check.sh        # writes builders/java/target/vecdsl-builder-0.1.0.jar
```

## Example

```java
import static org.ftn.vecdsl.builder.Vecdsl.*;
import org.ftn.vecdsl.builder.Json;
import org.ftn.vecdsl.builder.Vecdsl;
import org.ftn.vecdsl.builder.nodes.*;
import java.util.List;

var docs = ref("docs"); // docs.get("title") is "docs.title"
Script catalog = Vecdsl.program("quickstart", VendorId.DUCKDB)
    .statement("create", Create.builder().ifNotExists(true).definition(
        VectorCollection.builder("docs", docs.get("id")).fields(List.of(
            PayloadField.builder("id", EScalarDType.INT_).build(),
            VectorField.builder(EVectorDType.FLOAT_VECTOR).name("embedding").dimension(3L)
                .metric(EMetric.COSINE).build())).build()).build())
    .statement("find", VectorSearch.builder("docs", 2, queryVector(vector(0.8, 0.2, 0.0)), output("docs.id"))
        .build())
    .build();
System.out.println(Json.write(catalog.toIr()));
```

`catalog.toIr()` is the program as a map. The folder [examples](examples) has a quick start and larger programs.
