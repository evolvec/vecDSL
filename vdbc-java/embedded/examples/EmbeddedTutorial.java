import org.ftn.vecdsl.vdbc.Connection;
import org.ftn.vecdsl.vdbc.PreparedStatement;
import org.ftn.vecdsl.vdbc.Registry;
import org.ftn.vecdsl.vdbc.StatementInfo;
import org.ftn.vecdsl.vdbc.VdbcException;
import org.ftn.vecdsl.vdbc.embedded.Vecdsl;

/**
 * The README tutorial with the embedded helper: spec/conformance/duckdb_demo as a text block, its three parameters
 * declared without defaults and bound by name. At level VDBC Core (no driver) the execution reaches VC005; the unit
 * tests run the same program on DuckDB through vecdsl-driver-duckdb and compare it with the TCK's recording.
 */
public final class EmbeddedTutorial {

    public static final Vecdsl.Program PROGRAM = Vecdsl.program("""
        script productCatalog
        targets [ duckdb ]
        version "1.0"
        description "Product catalogue on embedded DuckDB with vss and fts: schema, writes, vector, keyword and hybrid search"
        param queryVector : vector
        param maxPrice : float
        param queryText : text

        connectLocal: create connection local path "vecdsl.duckdb"

        dropOld: drop products if-exists

        createProducts: create collection products consistency strong {
            primary id
            analyzer english tokenizer standard language "en"
            field id type int
            field title type varchar max-length 256 full-text analyzer english
            field category type varchar max-length 64
            field price type float
            field tags type array element-type varchar field-limit tagLimit array_len = 8
            vector-field embedding type float_vector dim 4 metric cosine {
                vector-index embeddingIndex family hnsw max-degree 16 build-candidates 200
            }
            payload-index categoryIndex on category kind keyword
        } if-not-exists

        seed: insert into products values [
            { id: 1, title: "Milvus in action: vector database design", category: "books", price: 39.5, tags: ["vector", "database"], embedding: [0.9, 0.1, 0.0, 0.1] },
            { id: 2, title: "Approximate nearest neighbour search", category: "books", price: 52.0, tags: ["ann"], embedding: [0.8, 0.2, 0.1, 0.0] },
            { id: 3, title: "Espresso machine", category: "kitchen", price: 249.0, tags: ["coffee"], embedding: [0.0, 0.1, 0.9, 0.3] },
            { id: 4, title: "Graph databases explained", category: "books", price: 28.0, tags: ["graph", "database"], embedding: [0.5, 0.5, 0.2, 0.1] }
        ] wait

        similar: vector-search in products top 3 query vector $queryVector using embedding
            score similarity bounds min 0.2
            output [title, category, price]
            where category eq "books" and price lte $maxPrice

        keywords: search in products top 3 query text $queryText fields [title] output [title, price]

        hybrid: hybrid-search in products top 3 fusion rrf fusion-k 60 {
            vector { query vector $queryVector using embedding }
            keyword { query text $queryText fields [title] }
        } output [title, price]

        byId: get from products ids [1, 2] output [title, price]

        cheapBooks: count in products where category eq "books" and price lt 40

        reprice: update products set { price: 35.0 } ids [1] wait

        similarToFirst: recommend in products top 2 positive [1] negative [3] using embedding output [title]

        browse: scroll in products limit 10 output [title, tags] where tags contains "database"

        removeOne: delete from products ids [4] wait

        remaining: count in products
        """);

    private EmbeddedTutorial() {
    }

    /** The values of duckdb_demo's declarations. */
    public static Vecdsl.Program bound() {
        return PROGRAM.bind("queryVector", new float[] {0.9f, 0.1f, 0.0f, 0.1f}).bind("maxPrice", 60.0)
            .bind("queryText", "vector database");
    }

    public static void main(String[] args) {
        try (Connection connection = Registry.get().connect("vecdsl:duckdb::memory:");
             PreparedStatement statement = bound().prepare(connection)) {
            for (StatementInfo info : statement.statements()) {
                if (!info.parameters().isEmpty()) {
                    System.out.println(info.index() + " " + info.label() + " " + info.construct() + " reads " + info.parameters());
                }
            }
            try {
                statement.execute();
            } catch (VdbcException e) {
                System.out.println("bound: " + e.getCode() + " " + e.getMessage());
            }
        }
    }
}
