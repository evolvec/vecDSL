// vecdsl-lint example (Java): a product catalogue on DuckDB through VDBC.
//
// Detection forms (EMBEDDING.md, section 2): the language=vecdsl marker holds a valid program; the first argument of
// connection.prepare holds a program with a deliberate error (the field name `embeding`).
package example;

import org.ftn.vecdsl.vdbc.Connection;
import org.ftn.vecdsl.vdbc.PreparedStatement;
import org.ftn.vecdsl.vdbc.Vdbc;

public final class Catalog {
    // language=vecdsl
    static final String CATALOG = """
        script productCatalog
        targets [ duckdb, qdrant ]
        param queryVector : vector = [0.9, 0.1, 0.0, 0.1]
        param maxPrice : float = 60
        createProducts: create collection products {
            primary id
            field id type int
            field title type varchar max-length 256
            field price type float
            vector-field embedding type float_vector dim 4 metric cosine
        } if-not-exists
        similar: vector-search in products top 3 query vector $queryVector using embedding
            output [title, price] where price lte $maxPrice
        """;

    public static void main(String[] args) {
        try (Connection connection = Vdbc.connect("vecdsl:duckdb::memory:", java.util.Map.of())) {
            connection.prepare(CATALOG).execute("createProducts");
            PreparedStatement statement = connection.prepare("""
                script productSearch
                param queryVector : vector = [0.9, 0.1, 0.0, 0.1]
                createProducts: create collection products {
                    primary id
                    field id type int
                    vector-field embedding type float_vector dim 4 metric cosine
                } if-not-exists
                similar: vector-search in products top 3 query vector $queryVector using embeding output [id]
                """);
            statement.bind("queryVector", new float[] {0.8f, 0.2f, 0.1f, 0.0f});
            System.out.println(statement.execute("similar"));
        }
    }
}
