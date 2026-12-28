package org.ftn.vecdsl.builder.spike;

import java.util.Map;

import static org.ftn.vecdsl.builder.spike.IrSpike.*;

/** Spike usage: duckdb_demo's `cheapBooks` statement through the builders, and an exhaustive switch over a sealed
 * union (no default branch: the compiler checks that every permitted record is handled). */
public final class Usage {
    private Usage() {}

    static String describe(ConditionAny condition) {
        return switch (condition) {
            case AndCondition and -> "(" + describe(and.left()) + " and " + describe(and.right()) + ")";
            case OrCondition or -> "(" + describe(or.left()) + " or " + describe(or.right()) + ")";
            case NotCondition not -> "not " + describe(not.operand());
            case Predicate p -> p.target() + " " + p.op();
            case ElementPredicate e -> "element";
            case GeoPredicate g -> "geo";
            case Condition c -> "condition";
        };
    }

    public static void main(String[] args) {
        Predicate books = Predicate.builder(FieldPath.builder().field("products.category").build())
            .op(EComparisonOp.EQ).value(StringLit.builder("books").build()).build();
        Predicate cheap = Predicate.builder(FieldPath.builder().field("products.price").build())
            .op(EComparisonOp.LT).value(NumberLit.builder(40.0).build()).build();
        Count count = Count.builder("products").name("cheapBooks")
            .filter(FilterBlock.builder(AndCondition.builder(books, cheap).build()).build()).build();
        Map<String, Object> json = count.toJson();
        LiteralAny slot = ParamRef.builder("maxPrice").build();
        Diagnostic diagnostic = Diagnostic.builder("message").line(1L).column(1L).build();
        System.out.println(json);
        System.out.println(describe(AndCondition.builder(books, cheap).build()));
        System.out.println(slot.toJson() + " " + EMetric.COSINE.value() + " " + diagnostic.toJson());
    }
}
