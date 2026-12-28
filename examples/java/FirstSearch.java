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
