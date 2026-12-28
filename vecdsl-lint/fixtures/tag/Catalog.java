// The Java helper (EMBEDDING.md, section 10): the first argument of Vecdsl.program( or Vecdsl.of(, or of a statically
// imported program( or of(, in a file importing org.ftn.vecdsl.vdbc, whose text begins with script.
package example;

import static org.ftn.vecdsl.vdbc.embedded.Vecdsl.program;

import java.util.List;
import java.util.Map;

import org.ftn.vecdsl.vdbc.embedded.Vecdsl;

final class Catalog {

    static final Vecdsl.Program SIMILAR = Vecdsl.program("""
        script catalog
        targets [ duckdb ]
        param q : vector
        createItems: create collection items {
            primary id
            field id type int
            vector-field embedding type float_vector dim 2 metric cosine
        } if-not-exists
        similar: vector-search in items top 2 query vector $q using embedding output [id]
        """);

    static final Vecdsl.Program TYPO = Vecdsl.of("script typo\nl: list colections\n", Map.of());

    static final Vecdsl.Program STATIC = program("""
        script statics
        targets [ duckdb ]
        l: list collections
        """);

    // not the helper: another receiver, and a text that is not a program
    static final List<String> OTHER = List.of("script not-a-program");
    static final Vecdsl.Program PLAIN = Vecdsl.program("SELECT 1");

    private Catalog() {
    }
}
