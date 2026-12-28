package org.ftn.vecdsl.builder;

import java.lang.reflect.Constructor;
import java.lang.reflect.InvocationTargetException;
import java.lang.reflect.RecordComponent;
import java.util.ArrayList;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;

import org.ftn.vecdsl.builder.nodes.AndCondition;
import org.ftn.vecdsl.builder.nodes.BoolLit;
import org.ftn.vecdsl.builder.nodes.ConditionAny;
import org.ftn.vecdsl.builder.nodes.EComparisonOp;
import org.ftn.vecdsl.builder.nodes.EHostLanguage;
import org.ftn.vecdsl.builder.nodes.EParamType;
import org.ftn.vecdsl.builder.nodes.EQueryInputMode;
import org.ftn.vecdsl.builder.nodes.EnvRef;
import org.ftn.vecdsl.builder.nodes.FieldPath;
import org.ftn.vecdsl.builder.nodes.FilterBlock;
import org.ftn.vecdsl.builder.nodes.InlineRecords;
import org.ftn.vecdsl.builder.nodes.ListLit;
import org.ftn.vecdsl.builder.nodes.LiteralAny;
import org.ftn.vecdsl.builder.nodes.MethodAny;
import org.ftn.vecdsl.builder.nodes.NotCondition;
import org.ftn.vecdsl.builder.nodes.NullLit;
import org.ftn.vecdsl.builder.nodes.NumberLit;
import org.ftn.vecdsl.builder.nodes.OrCondition;
import org.ftn.vecdsl.builder.nodes.OutputSpec;
import org.ftn.vecdsl.builder.nodes.ParamRef;
import org.ftn.vecdsl.builder.nodes.Parameter;
import org.ftn.vecdsl.builder.nodes.ParameterAny;
import org.ftn.vecdsl.builder.nodes.Predicate;
import org.ftn.vecdsl.builder.nodes.QueryInput;
import org.ftn.vecdsl.builder.nodes.RecordEntry;
import org.ftn.vecdsl.builder.nodes.RecordLiteral;
import org.ftn.vecdsl.builder.nodes.RecordLiteralAny;
import org.ftn.vecdsl.builder.nodes.Script;
import org.ftn.vecdsl.builder.nodes.SparseEntry;
import org.ftn.vecdsl.builder.nodes.SparseLit;
import org.ftn.vecdsl.builder.nodes.SparseEntryAny;
import org.ftn.vecdsl.builder.nodes.StringLit;
import org.ftn.vecdsl.builder.nodes.VendorId;

/**
 * The ergonomic layer (BUILDERS.md, section 2, layer b): short forms that only construct node-layer records, the same
 * functions as the Python builder in camel case. Nothing here adds meaning: every result is a record of
 * `org.ftn.vecdsl.builder.nodes`, so `toIr()` of a program written with short forms equals the program written with
 * builders. Use with `import static org.ftn.vecdsl.builder.Vecdsl.*;`.
 */
public final class Vecdsl {
    private Vecdsl() {}

    // ------------------------------------------------------------------------------------------------ literals

    /** A string literal. */
    public static StringLit lit(String value) {
        return StringLit.builder(value).build();
    }

    /** A number literal. */
    public static NumberLit lit(double value) {
        return NumberLit.builder(value).build();
    }

    /** A boolean literal. */
    public static BoolLit lit(boolean value) {
        return BoolLit.builder().value(value).build();
    }

    /** The `null` literal. */
    public static NullLit litNull() {
        return NullLit.builder().build();
    }

    /** A list literal of literals. */
    public static ListLit list(LiteralAny... items) {
        return ListLit.builder().items(List.of(items)).build();
    }

    /** A dense vector literal: `vector(0.9, 0.1, 0.0)`. */
    public static ListLit vector(double... values) {
        List<LiteralAny> items = new ArrayList<>(values.length);
        for (double v : values) {
            items.add(NumberLit.builder(v).build());
        }
        return ListLit.builder().items(items).build();
    }

    /** A sparse vector literal from index to weight, in the map's iteration order. */
    public static SparseLit sparse(Map<Long, Double> entries) {
        List<SparseEntryAny> out = new ArrayList<>();
        entries.forEach((index, weight) -> out.add(SparseEntry.builder(index, weight).build()));
        return SparseLit.builder().entries(out).build();
    }

    /** `$name`: a reference to a program parameter (SEMANTICS N9). */
    public static ParamRef param(String name) {
        return ParamRef.builder(name).build();
    }

    /** `env("V")`: an environment reference, resolved at execution (SEMANTICS N9). */
    public static EnvRef env(String variable) {
        return EnvRef.builder(variable).build();
    }

    /** Qualified names below a named object: `ref("products").get("title")` is `products.title` (SEMANTICS N12). */
    public static Ref ref(String path) {
        return new Ref(path);
    }

    /** A path of qualified names. */
    public record Ref(String path) {
        /** The qualified name of a member. */
        public String get(String name) {
            return path + "." + name;
        }

        /** A reference one level below. */
        public Ref child(String name) {
            return new Ref(get(name));
        }

        @Override
        public String toString() {
            return path;
        }
    }

    /** A field path with optional sub-fields. */
    public static FieldPath fieldPath(String field, String... subFields) {
        return FieldPath.builder().field(field).subFields(List.of(subFields)).build();
    }

    // ------------------------------------------------------------------------------------------------ filters

    private static Predicate predicate(String field, EComparisonOp op, LiteralAny value) {
        return Predicate.builder(FieldPath.builder().field(field).build()).op(op).value(value).build();
    }

    /** `field == value`. */
    public static Predicate eq(String field, LiteralAny value) {
        return predicate(field, EComparisonOp.EQ, value);
    }

    /** `field != value`. */
    public static Predicate neq(String field, LiteralAny value) {
        return predicate(field, EComparisonOp.NEQ, value);
    }

    /** `field < value`. */
    public static Predicate lt(String field, LiteralAny value) {
        return predicate(field, EComparisonOp.LT, value);
    }

    /** `field <= value`. */
    public static Predicate lte(String field, LiteralAny value) {
        return predicate(field, EComparisonOp.LTE, value);
    }

    /** `field > value`. */
    public static Predicate gt(String field, LiteralAny value) {
        return predicate(field, EComparisonOp.GT, value);
    }

    /** `field >= value`. */
    public static Predicate gte(String field, LiteralAny value) {
        return predicate(field, EComparisonOp.GTE, value);
    }

    /** `field in [values]`. */
    public static Predicate in(String field, LiteralAny... values) {
        return predicate(field, EComparisonOp.IN, list(values));
    }

    /** `field contains value`. */
    public static Predicate contains(String field, LiteralAny value) {
        return predicate(field, EComparisonOp.CONTAINS, value);
    }

    /** Left-nested, as the grammar parses `a and b and c` (`{AndCondition.left=current}`). */
    public static AndCondition and(ConditionAny first, ConditionAny second, ConditionAny... more) {
        AndCondition out = AndCondition.builder(first, second).build();
        for (ConditionAny c : more) {
            out = AndCondition.builder(out, c).build();
        }
        return out;
    }

    /** Left-nested `or`. */
    public static OrCondition or(ConditionAny first, ConditionAny second, ConditionAny... more) {
        OrCondition out = OrCondition.builder(first, second).build();
        for (ConditionAny c : more) {
            out = OrCondition.builder(out, c).build();
        }
        return out;
    }

    /** `not condition`. */
    public static NotCondition not(ConditionAny operand) {
        return NotCondition.builder(operand).build();
    }

    /** `where condition`. */
    public static FilterBlock where(ConditionAny condition) {
        return FilterBlock.builder(condition).build();
    }

    // ------------------------------------------------------------------------------------------------ inputs, outputs, records

    /** A query vector input. */
    public static QueryInput queryVector(LiteralAny value) {
        return QueryInput.builder(EQueryInputMode.VECTOR, value).build();
    }

    /** A query text input. */
    public static QueryInput queryText(LiteralAny value) {
        return QueryInput.builder(EQueryInputMode.TEXT, value).build();
    }

    /** An output list of fields. */
    public static OutputSpec output(String... fields) {
        return OutputSpec.builder().fields(List.of(fields)).build();
    }

    /** One inline record in the order written: `row("id", lit(1), "title", lit("a"))`. */
    public static Map<String, LiteralAny> row(Object... keysAndValues) {
        if (keysAndValues.length % 2 != 0) {
            throw new BuilderError("row: keys and values come in pairs");
        }
        Map<String, LiteralAny> out = new LinkedHashMap<>();
        for (int i = 0; i < keysAndValues.length; i += 2) {
            if (!(keysAndValues[i] instanceof String key) || !(keysAndValues[i + 1] instanceof LiteralAny value)) {
                throw new BuilderError("row: expected a field name and a literal at position " + i);
            }
            out.put(key, value);
        }
        return out;
    }

    /** Inline records; each key is a field of `collection` and becomes the qualified name `collection.key`. */
    @SafeVarargs
    public static InlineRecords records(String collection, Map<String, LiteralAny>... rows) {
        List<RecordLiteralAny> out = new ArrayList<>();
        for (Map<String, LiteralAny> row : rows) {
            List<org.ftn.vecdsl.builder.nodes.RecordEntryAny> entries = new ArrayList<>();
            new LinkedHashMap<>(row).forEach((k, v) -> entries.add(RecordEntry.builder(collection + "." + k, v).build()));
            out.add(RecordLiteral.builder().entries(entries).build());
        }
        return InlineRecords.builder().records(out).build();
    }

    // ------------------------------------------------------------------------------------------------ statements and programs

    /** The statement with its label (`name: statement`): the same record with the component `name` replaced. */
    @SuppressWarnings("unchecked")
    public static <M extends MethodAny> M label(String name, M statement) {
        RecordComponent[] components = statement.getClass().getRecordComponents();
        Object[] values = new Object[components.length];
        Class<?>[] types = new Class<?>[components.length];
        boolean found = false;
        try {
            for (int i = 0; i < components.length; i++) {
                types[i] = components[i].getType();
                if (components[i].getName().equals("name")) {
                    values[i] = name;
                    found = true;
                } else {
                    values[i] = components[i].getAccessor().invoke(statement);
                }
            }
            if (!found) {
                throw new BuilderError(statement.getClass().getSimpleName() + ": a statement without a label");
            }
            Constructor<?> constructor = statement.getClass().getDeclaredConstructor(types);
            return (M) constructor.newInstance(values);
        } catch (InvocationTargetException e) {
            if (e.getCause() instanceof RuntimeException runtime) {
                throw runtime;
            }
            throw new IllegalStateException(e.getCause());
        } catch (ReflectiveOperationException e) {
            throw new IllegalStateException(e);
        }
    }

    /** A program built statement by statement: `program("p", VendorId.DUCKDB).param(...).statement(...)`. */
    public static ProgramBuilder program(String name, VendorId... targets) {
        return new ProgramBuilder(name, List.of(targets));
    }

    /** The program builder of `program(...)`: `build()` gives the `Script`, `toIr()` its IR document. */
    public static final class ProgramBuilder {
        private final String name;
        private final List<VendorId> targets;
        private String version;
        private String description;
        private EHostLanguage hostLanguage;
        private final List<ParameterAny> parameters = new ArrayList<>();
        private final List<MethodAny> methods = new ArrayList<>();

        ProgramBuilder(String name, List<VendorId> targets) {
            this.name = name;
            this.targets = targets;
        }

        /** `version "..."`. */
        public ProgramBuilder version(String value) {
            this.version = value;
            return this;
        }

        /** `description "..."`. */
        public ProgramBuilder description(String value) {
            this.description = value;
            return this;
        }

        /** `host-language ...`. */
        public ProgramBuilder hostLanguage(EHostLanguage value) {
            this.hostLanguage = value;
            return this;
        }

        /** A parameter without default. */
        public ProgramBuilder param(String paramName, EParamType type) {
            parameters.add(Parameter.builder(paramName, type).build());
            return this;
        }

        /** A parameter with a default. */
        public ProgramBuilder param(String paramName, EParamType type, LiteralAny defaultValue) {
            parameters.add(Parameter.builder(paramName, type).defaultValue(defaultValue).build());
            return this;
        }

        /** A statement, labeled when `label` is not null. */
        public ProgramBuilder statement(String label, MethodAny method) {
            methods.add(label == null ? method : label(label, method));
            return this;
        }

        /** The `Script`. */
        public Script build() {
            return Script.builder(name).targets(targets).version(version).description(description)
                .hostLanguage(hostLanguage).parameters(parameters).methods(methods).build();
        }

        /** The IR document. */
        public Map<String, Object> toIr() {
            return build().toIr();
        }
    }
}
