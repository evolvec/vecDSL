// The README quick start in Java: a collection, an insert and a filtered hybrid search (hand-written, short forms).
package org.ftn.vecdsl.builder.examples;

import static org.ftn.vecdsl.builder.Vecdsl.eq;
import static org.ftn.vecdsl.builder.Vecdsl.lit;
import static org.ftn.vecdsl.builder.Vecdsl.output;
import static org.ftn.vecdsl.builder.Vecdsl.queryText;
import static org.ftn.vecdsl.builder.Vecdsl.queryVector;
import static org.ftn.vecdsl.builder.Vecdsl.records;
import static org.ftn.vecdsl.builder.Vecdsl.ref;
import static org.ftn.vecdsl.builder.Vecdsl.row;
import static org.ftn.vecdsl.builder.Vecdsl.vector;
import static org.ftn.vecdsl.builder.Vecdsl.where;

import java.util.List;

import org.ftn.vecdsl.builder.Json;
import org.ftn.vecdsl.builder.Vecdsl;
import org.ftn.vecdsl.builder.Vecdsl.Ref;
import org.ftn.vecdsl.builder.nodes.Create;
import org.ftn.vecdsl.builder.nodes.EFusionType;
import org.ftn.vecdsl.builder.nodes.EMetric;
import org.ftn.vecdsl.builder.nodes.EScalarDType;
import org.ftn.vecdsl.builder.nodes.EVectorDType;
import org.ftn.vecdsl.builder.nodes.HybridSearch;
import org.ftn.vecdsl.builder.nodes.Insert;
import org.ftn.vecdsl.builder.nodes.KeywordLeg;
import org.ftn.vecdsl.builder.nodes.PayloadField;
import org.ftn.vecdsl.builder.nodes.Script;
import org.ftn.vecdsl.builder.nodes.SearchFieldRef;
import org.ftn.vecdsl.builder.nodes.VectorCollection;
import org.ftn.vecdsl.builder.nodes.VectorField;
import org.ftn.vecdsl.builder.nodes.VectorLeg;
import org.ftn.vecdsl.builder.nodes.VendorId;

/** The quick start program; `main` prints its IR document. */
public final class Quickstart {
    private Quickstart() {}

    /** The program. */
    public static Script program() {
        Ref docs = ref("docs");
        return Vecdsl.program("quickstart", VendorId.DUCKDB)
            .statement("create", Create.builder().ifNotExists(true).definition(
                VectorCollection.builder("docs", docs.get("id")).fields(List.of(
                    PayloadField.builder("id", EScalarDType.INT_).build(),
                    PayloadField.builder("title", EScalarDType.VARCHAR).fullText(true).build(),
                    PayloadField.builder("lang", EScalarDType.VARCHAR).build(),
                    VectorField.builder(EVectorDType.FLOAT_VECTOR).name("embedding").dimension(3L)
                        .metric(EMetric.COSINE).build())).build()).build())
            .statement("seed", Insert.builder("docs", records("docs",
                row("id", lit(1), "title", lit("vector search"), "lang", lit("en"),
                    "embedding", vector(0.9, 0.1, 0.0)),
                row("id", lit(2), "title", lit("keyword search"), "lang", lit("de"),
                    "embedding", vector(0.1, 0.9, 0.0)))).waitForPersistence(true).build())
            .statement("find", HybridSearch.builder("docs", 2, output(docs.get("title")))
                .fusion(EFusionType.RRF)
                .filter(where(eq(docs.get("lang"), lit("en"))))
                .legs(List.of(
                    VectorLeg.builder().input(queryVector(vector(0.8, 0.2, 0.0))).vectorField(docs.get("embedding"))
                        .build(),
                    KeywordLeg.builder().input(queryText(lit("vector")))
                        .searchFields(List.of(SearchFieldRef.builder(docs.get("title")).build())).build()))
                .build())
            .build();
    }

    /** Prints the IR document of the program. */
    public static void main(String[] args) {
        System.out.println(Json.write(program().toIr()));
    }
}
