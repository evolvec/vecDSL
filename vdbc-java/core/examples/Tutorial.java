import java.util.Map;

import org.ftn.vecdsl.vdbc.Capabilities;
import org.ftn.vecdsl.vdbc.Connection;
import org.ftn.vecdsl.vdbc.Diagnostic;
import org.ftn.vecdsl.vdbc.PreparedStatement;
import org.ftn.vecdsl.vdbc.ProvenanceEntry;
import org.ftn.vecdsl.vdbc.Registry;
import org.ftn.vecdsl.vdbc.StatementInfo;
import org.ftn.vecdsl.vdbc.VdbcException;

/** The tutorial of vdbc-java/README.md: prepare, inspect, bind and execute at level VDBC Core (no driver: VC005). */
public final class Tutorial {

    private static final String PROGRAM = """
        script tutorial
        targets [ duckdb ]
        param queryVector : vector

        createItems: create collection items {
            primary id
            field id type int
            field title type varchar max-length 128 full-text
            vector-field embedding type float_vector dim 4 metric cosine
        } if-not-exists

        similar: vector-search in items top 3 query vector $queryVector using embedding output [title]
        """;

    private Tutorial() {
    }

    public static void main(String[] args) {
        Registry registry = Registry.get();
        try (Connection connection = registry.connect("vecdsl:duckdb::memory:")) {
            PreparedStatement prepared = connection.prepare(PROGRAM);
            for (StatementInfo statement : prepared.statements()) {
                System.out.println(statement.index() + " " + statement.label() + " " + statement.construct() + " "
                    + statement.kind() + " reads " + statement.parameters());
                for (ProvenanceEntry entry : statement.provenance()) {
                    System.out.println("    " + entry.construct() + ": " + entry.status());
                }
            }
            Capabilities capabilities = connection.capabilities();
            System.out.println("coverage of " + capabilities.target() + ": " + capabilities.coverage().rows()
                + " rows, index " + capabilities.coverage().sha256().substring(0, 12) + "...");
            System.out.println("runnable here: " + prepared.report().runnable());
            try {
                prepared.execute("similar");
            } catch (VdbcException e) {
                System.out.println("unbound: " + e.getCode() + " " + e.getMessage());
            }
            prepared.bindAll(Map.of("queryVector", new float[] {0.9f, 0.1f, 0f, 0.1f}));
            try {
                prepared.execute("similar");
            } catch (VdbcException e) {
                Diagnostic d = e.getDiagnostics().get(0);
                System.out.println("bound: " + e.getCode() + " (" + e.getCategory() + ", detail " + d.detail() + "): "
                    + e.getMessage());
            }
        }
    }
}
