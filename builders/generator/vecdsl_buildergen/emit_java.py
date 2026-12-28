"""Java emitter (BUILDERS.md, section 10).

Two forms from the same model and naming map:

- `emit_package`: the node layer of the Java builder for every $def, one file per type in the package
  `org.ftn.vecdsl.builder.nodes` (`builders/java/src/main/java/...`), sealed interfaces with explicit `permits`, and
  `Schema.java`, the table that `Ir2Builder` reads;
- `emit` (spike): the spike roots (the same five $defs as the TypeScript spike) and the $defs they need, as one
  compilation unit `builders/spikes/java/org/ftn/vecdsl/builder/spike/IrSpike.java` (Java 21).

Per $def:
- enumeration: a Java `enum` with UPPER_SNAKE constants and `value()`, the IR literal;
- union `X.any`: a `sealed interface XAny extends Node` whose permitted subclasses are inferred from the compilation
  unit (JLS 8.1.6); a record may implement several sealed interfaces, as a node may be in several unions;
- node: a `record` whose components are the IR members (`$type` is not a component, it is the constant `TYPE`);
  the canonical constructor rejects null for grammar-required components and replaces null lists and maps by empty
  ones (N1); `builder(required...)` takes the required components as parameters, so a missing one is a compile
  error, and the builder's setters take the optional ones; `toJson()` gives the IR object as a `Map`.
"""

from __future__ import annotations

from . import naming
from .model import (Array, Const, EnumInline, EnumRef, Model, NodeDef, NodeRef, Nullable, Prim, Prop, QName,
                    StringMap, TypeExpr, VendorMap, closure, is_required)
from .emit_typescript import SPIKE_ROOTS

PACKAGE = "org.ftn.vecdsl.builder.spike"


def _type(expr: TypeExpr, boxed: bool = False) -> str:
    if isinstance(expr, Nullable):
        return _type(expr.inner, True)
    if isinstance(expr, Prim):
        if expr.name == "string":
            return "String"
        primitive = {"integer": "long", "number": "double", "boolean": "boolean"}[expr.name]
        return {"long": "Long", "double": "Double", "boolean": "Boolean"}[primitive] if boxed else primitive
    if isinstance(expr, QName):
        return "String"
    if isinstance(expr, (EnumRef, NodeRef)):
        return naming.java_type(expr.name)
    if isinstance(expr, Array):
        return f"List<{_type(expr.item, True)}>"
    if isinstance(expr, VendorMap):
        return f"Map<VendorId, List<List<{_type(expr.item, True)}>>>"
    if isinstance(expr, StringMap):
        return f"Map<String, {_type(expr.value, True)}>"
    if isinstance(expr, EnumInline):
        return "String"
    raise TypeError(expr)


def _effective(prop: Prop) -> TypeExpr:
    return prop.type.inner if prop.required and isinstance(prop.type, Nullable) else prop.type


def _required(prop: Prop) -> bool:
    return is_required(prop)


def _node(node: NodeDef, selected: set[str]) -> list[str]:
    name = naming.java_type(node.name)
    props = [p for p in node.props if not isinstance(p.type, Const)]
    consts = [p for p in node.props if isinstance(p.type, Const)]
    unions = [naming.java_type(u) for u in node.unions if u in selected]
    implements = ", ".join(unions) if unions else "Node"
    components = ", ".join(f"{_type(_effective(p))} {naming.java_field(p.json)}" for p in props)
    lines = [f"    /** IR {'node `' + str(node.tag) + '`' if node.tag else 'type `' + node.name + '`'}. */",
             f"    public record {name}({components}) implements {implements} {{"]
    if node.tag:
        lines.append(f'        public static final String TYPE = "{node.tag}";')
    for p in consts:
        lines.append(f'        public static final String {naming.java_field(p.json).upper()} = "{p.type.value}";')  # type: ignore[union-attr]
    lines.append(f"        public {name} {{")
    for p in props:
        field = naming.java_field(p.json)
        expr = _effective(p)
        if _required(p) and _type(expr)[0].isupper():
            lines.append(f'            Objects.requireNonNull({field}, "{name}.{field}");')
        if isinstance(expr, Array):
            lines.append(f"            {field} = {field} == null ? List.of() : List.copyOf({field});")
        if isinstance(expr, (VendorMap, StringMap)):
            lines.append(f"            {field} = {field} == null ? Map.of() : Map.copyOf({field});")
        if isinstance(expr, EnumInline):
            lines.append(f'            {field} = {field} == null ? "{expr.values[-1]}" : {field};')
    lines.append("        }")
    required = [p for p in props if _required(p)]
    params = ", ".join(f"{_type(_effective(p))} {naming.java_field(p.json)}" for p in required)
    args = ", ".join(naming.java_field(p.json) for p in required)
    lines.append(f"        public static Builder builder({params}) {{")
    lines.append("            Builder builder = new Builder();")
    for p in required:
        field = naming.java_field(p.json)
        lines.append(f"            builder.{field} = {field};")
    lines.append("            return builder;")
    lines.append("        }")
    lines.append("        public static final class Builder {")
    for p in props:
        expr = _effective(p)
        initial = ""
        if expr == Prim("boolean"):
            initial = " = false"
        lines.append(f"            private {_type(expr)} {naming.java_field(p.json)}{initial};")
    lines.append("            private Builder() {}")
    for p in props:
        if _required(p):
            continue
        field = naming.java_field(p.json)
        lines.append(f"            public Builder {naming.java_builder_method(p.json)}({_type(_effective(p))} value) "
                     f"{{ this.{field} = value; return this; }}")
    lines.append(f"            public {name} build() {{ return new {name}({', '.join(naming.java_field(p.json) for p in props)}); }}")
    lines.append("        }")
    lines.append("        @Override public Map<String, Object> toJson() {")
    lines.append("            Map<String, Object> out = new LinkedHashMap<>();")
    if node.tag:
        lines.append('            out.put("$type", TYPE);')
    for p in node.props:
        if isinstance(p.type, Const):
            lines.append(f'            out.put("{p.json}", {naming.java_field(p.json).upper()});')
        else:
            lines.append(f'            out.put("{p.json}", Node.json({naming.java_field(p.json)}));')
    lines.append("            return out;")
    lines.append("        }")
    lines.append("    }")
    del args
    return lines


def emit(model: Model) -> dict[str, str]:
    names = closure(model, SPIKE_ROOTS)
    selected = set(names)
    out = ["// Generated by builders/generator (run.py spikes) from spec/ir/vecdsl-ir-1.1.schema.json and",
           "// spec/GRAMMAR.md. Do not edit by hand. Spike: the roots " + ", ".join(SPIKE_ROOTS),
           f"// and the {len(names)} $defs they need (BUILDERS.md, section 10).",
           f"package {PACKAGE};", "",
           "import java.util.LinkedHashMap;", "import java.util.List;", "import java.util.Map;",
           "import java.util.Objects;", "",
           "/** The node layer of the Java builder, spike. */",
           "public final class IrSpike {",
           "    private IrSpike() {}", "",
           "    /** Every node and document-level type. */",
           "    public interface Node {",
           "        Map<String, Object> toJson();",
           "        /** The IR form of a member value: nodes, enumerations, lists and maps recursively. */",
           "        static Object json(Object value) {",
           "            if (value instanceof Node node) return node.toJson();",
           "            if (value instanceof IrEnum literal) return literal.value();",
           "            if (value instanceof List<?> list) return list.stream().map(Node::json).toList();",
           "            if (value instanceof Map<?, ?> map) {",
           "                Map<String, Object> out = new LinkedHashMap<>();",
           "                map.forEach((k, v) -> out.put(k instanceof IrEnum e ? e.value() : String.valueOf(k), json(v)));",
           "                return out;",
           "            }",
           "            return value;",
           "        }",
           "    }", "",
           "    /** Every enumeration: `value()` is the IR literal. */",
           "    public interface IrEnum { String value(); }", ""]
    for e in model.enums:
        if e.name not in selected:
            continue
        name = naming.java_type(e.name)
        members = ",\n".join(f'        {naming.java_enum_member(v)}("{v}")' for v in e.values)
        out += [f"    /** IR enumeration `{e.name}`. */",
                f"    public enum {name} implements IrEnum {{", members + ";",
                "        private final String value;",
                f"        {name}(String value) {{ this.value = value; }}",
                "        @Override public String value() { return value; }",
                "    }", ""]
    for union in model.unions:
        if union.name in selected:
            out += [f"    /** IR union `{union.name}`: permitted subclasses are the records below that implement it. */",
                    f"    public sealed interface {naming.java_type(union.name)} extends Node {{}}", ""]
    for node in model.nodes:
        if node.name in selected:
            out += _node(node, selected)
            out.append("")
    out.append("}")
    out.append("")
    return {"java/org/ftn/vecdsl/builder/spike/IrSpike.java": "\n".join(out)}


# ---------------------------------------------------------------- the package form

NODES_PACKAGE = "org.ftn.vecdsl.builder.nodes"
NODES_DIR = "java/src/main/java/org/ftn/vecdsl/builder/nodes/"
PACKAGE_HEADER = """// Generated by builders/generator (run.py java) from {schema} and {grammar}.
// Do not edit by hand: change the schema or the generator and run `python builders/generator/run.py java`.
// vecDSL IR {version}.
package {package};
"""


def _code(prop: Prop) -> str:
    from .emit_python import code
    return code(_effective(prop))


def _check_line(name: str, prop: Prop) -> str | None:
    """The statement of the compact constructor for one component, or None when the type system suffices."""
    field = naming.java_field(prop.json)
    where = f'"{name}.{field}"'
    expr = _effective(prop)
    inner = expr.inner if isinstance(expr, Nullable) else expr
    if isinstance(expr, Array):
        item = expr.item.inner if isinstance(expr.item, Nullable) else expr.item
        if isinstance(item, QName):
            return f"{field} = Node.qnames({field}, {where});"
        return f"{field} = Node.list({field}, {where});"
    if isinstance(expr, VendorMap):
        return f"{field} = Node.vendorMap({field}, {where});"
    if isinstance(expr, StringMap):
        return f"{field} = Node.stringMap({field}, {where});"
    if isinstance(expr, EnumInline):
        values = ", ".join(f'"{v}"' for v in expr.values)
        return f'{field} = {field} == null ? "{expr.values[-1]}" : Node.oneOf({field}, {where}, {values});'
    required = _required(prop) and _type(expr)[0].isupper()
    if isinstance(inner, QName):
        value = f"Node.require({field}, {where})" if required else field
        return f"{field} = Node.qname({value}, {where});"
    if required:
        return f"Node.require({field}, {where});"
    return None


def _package_node(node: NodeDef, program_def: str, version: str) -> str:
    name = naming.java_type(node.name)
    props = [p for p in node.props if not isinstance(p.type, Const)]
    consts = [p for p in node.props if isinstance(p.type, Const)]
    unions = [naming.java_type(u) for u in node.unions]
    implements = ", ".join(unions) if unions else "Node"
    what = f"node `{node.tag}`" if node.tag else f"type `{node.name}`"
    required = [p for p in props if _required(p)]
    doc = f"IR {what}."
    if node.unions:
        doc += " In " + ", ".join(f"`{u}`" for u in node.unions) + "."
    if required:
        doc += " Required: " + ", ".join(naming.java_field(p.json) for p in required) + "."
    if node.norm:
        doc += " The toolchain adds `$norm`."
    lines = ["", "import java.util.LinkedHashMap;", "import java.util.List;", "import java.util.Map;", "",
             "import org.ftn.vecdsl.builder.Node;", "", f"/** {doc} */"]
    if props:
        lines.append(f"public record {name}(")
        for index, p in enumerate(props):
            lines.append(f"        {_type(_effective(p))} {naming.java_field(p.json)}"
                         + ("," if index < len(props) - 1 else ") implements " + implements + " {"))
    else:
        lines.append(f"public record {name}() implements {implements} {{")
    if node.tag:
        lines.append("    /** The `$type` of this node. */")
        lines.append(f'    public static final String TYPE = "{node.tag}";')
    for p in consts:
        lines.append(f'    /** The constant member `{p.json}`. */')
        lines.append(f'    public static final String {naming.java_field(p.json).upper()} = "{p.type.value}";'  # type: ignore[union-attr]
                     )
    if node.name == program_def:
        lines.append("    /** The IR version `toIr()` writes. */")
        lines.append(f'    public static final String IR_VERSION = "{version}";')
    checks = [c for c in (_check_line(name, p) for p in props) if c]
    if checks:
        lines.append("")
        lines.append("    /** Checks required components and references; copies lists and maps (immutable, never null). */")
        lines.append(f"    public {name} {{")
        lines.extend(f"        {c}" for c in checks)
        lines.append("    }")
    params = ", ".join(f"{_type(_effective(p))} {naming.java_field(p.json)}" for p in required)
    lines.append("")
    lines.append("    /** A builder; the arguments are the required components" + (" (none)" if not required else "")
                 + ". */")
    lines.append(f"    public static Builder builder({params}) {{")
    lines.append("        Builder builder = new Builder();")
    for p in required:
        field = naming.java_field(p.json)
        lines.append(f"        builder.{field} = {field};")
    lines.append("        return builder;")
    lines.append("    }")
    lines.append("")
    lines.append(f"    /** Builder of {name}: one setter per optional component. */")
    lines.append("    public static final class Builder {")
    for p in props:
        expr = _effective(p)
        initial = " = false" if expr == Prim("boolean") else ""
        lines.append(f"        private {_type(expr)} {naming.java_field(p.json)}{initial};")
    lines.append("")
    lines.append("        private Builder() {}")
    for p in props:
        if _required(p):
            continue
        field = naming.java_field(p.json)
        lines.append("")
        lines.append(f"        /** Sets `{p.json}`. */")
        lines.append(f"        public Builder {naming.java_builder_method(p.json)}({_type(_effective(p))} value) {{")
        lines.append(f"            this.{field} = value;")
        lines.append("            return this;")
        lines.append("        }")
    lines.append("")
    lines.append(f"        /** The {name}. */")
    lines.append(f"        public {name} build() {{")
    lines.append(f"            return new {name}({', '.join(naming.java_field(p.json) for p in props)});")
    lines.append("        }")
    lines.append("    }")
    lines.append("")
    lines.append("    @Override")
    lines.append("    public Map<String, Object> toJson() {")
    lines.append("        Map<String, Object> out = new LinkedHashMap<>();")
    if node.tag:
        lines.append('        out.put("$type", TYPE);')
    for p in node.props:
        if isinstance(p.type, Const):
            lines.append(f'        out.put("{p.json}", {naming.java_field(p.json).upper()});')
        else:
            lines.append(f'        out.put("{p.json}", Node.json({naming.java_field(p.json)}));')
    lines.append("        return out;")
    lines.append("    }")
    if node.name == program_def:
        lines.append("")
        lines.append("    /** The IR document of this program: `vecdsl-ir`, `program`, empty `spans` and `literals`, no")
        lines.append("     * `$norm` (BUILDERS.md, section 6). */")
        lines.append("    public Map<String, Object> toIr() {")
        lines.append("        return Node.document(IR_VERSION, this);")
        lines.append("    }")
    lines.append("}")
    lines.append("")
    return "\n".join(lines)


def _package_enum(name: str, values: tuple[str, ...], def_name: str) -> str:
    lines = ["", "import org.ftn.vecdsl.builder.IrEnum;", "", f"/** IR enumeration `{def_name}`. */",
             f"public enum {name} implements IrEnum {{"]
    for index, value in enumerate(values):
        lines.append(f'    {naming.java_enum_member(value)}("{value}")' + ("," if index < len(values) - 1 else ";"))
    lines += ["", "    private final String value;", "", f"    {name}(String value) {{", "        this.value = value;",
              "    }", "", "    /** The IR literal. */", "    @Override", "    public String value() {",
              "        return value;", "    }", "}", ""]
    return "\n".join(lines)


def _package_union(name: str, members: tuple[str, ...], def_name: str) -> str:
    lines = ["", "import org.ftn.vecdsl.builder.Node;", "",
             f"/** IR union `{def_name}`: the node types it admits, discriminated by `$type`. */",
             f"public sealed interface {name} extends Node"]
    names = [naming.java_type(m) for m in members]
    lines.append("        permits " + ", ".join(names[:1]) + ("," if len(names) > 1 else " {"))
    for index, member in enumerate(names[1:], start=1):
        lines.append(f"        {member}" + ("," if index < len(names) - 1 else " {"))
    lines += ["}", ""]
    return "\n".join(lines)


def _schema(model: Model, program_def: str) -> str:
    lines = ["", "import java.util.LinkedHashMap;", "import java.util.List;", "import java.util.Map;", "",
             "/** The table of the node layer, for code that is generic over it (`Ir2Builder`, the TCK): per node or",
             " * document type its `$type`, Java name and members (JSON key, Java name, type code, required), the",
             " * members of every union and the Java name of every enumeration. Type codes as in the Python runtime:",
             " * s i n b q, e:Enum, u:Def, ?nullable, [list, x:vendor blocks, m:string map, c:constant, k:inline enum. */",
             "public final class Schema {",
             "    private Schema() {}", "",
             "    /** One member of a type. */",
             "    public record Member(String json, String java, String code, boolean required) {}", "",
             "    /** A node type (tag not null) or a document-level type (tag null). */",
             "    public record Type(String def, String tag, String java, List<Member> members) {}", "",
             '    /** The IR version the node layer writes. */',
             f'    public static final String IR_VERSION = "{model.ir_version}";',
             '    /** The $def of the IR document\'s `program`. */',
             f'    public static final String PROGRAM = "{program_def}";', "",
             "    /** Every node and document-level type by its $def name (for nodes, the `$type`). */",
             "    public static final Map<String, Type> TYPES;",
             "    /** Every union `X.any` by name: the $defs it admits. */",
             "    public static final Map<String, List<String>> UNIONS;",
             "    /** Every enumeration $def: its Java type. */",
             "    public static final Map<String, String> ENUMS;", "",
             "    // def#tag#java#json:java:code:required;...  (tag `-` for a document-level type)",
             "    private static final String[] TYPE_ROWS = {"]
    for node in model.nodes:
        members = ";".join(f"{p.json}:{naming.java_field(p.json) if not isinstance(p.type, Const) else '-'}:"
                           f"{_code(p)}:{'1' if _required(p) and not isinstance(p.type, Const) else '0'}"
                           for p in node.props)
        lines.append(f'        "{node.name}#{node.tag or "-"}#{naming.java_type(node.name)}#{members}",')
    lines.append("    };")
    lines.append("    private static final String[] UNION_ROWS = {")
    for union in model.unions:
        lines.append(f'        "{union.name}#' + ",".join(union.members) + '",')
    lines.append("    };")
    lines.append("    private static final String[] ENUM_ROWS = {")
    for e in model.enums:
        lines.append(f'        "{e.name}#{naming.java_type(e.name)}",')
    lines.append("    };")
    lines += ["",
              "    static {",
              "        Map<String, Type> types = new LinkedHashMap<>();",
              "        for (String row : TYPE_ROWS) {",
              '            String[] part = row.split("#", -1);',
              "            List<Member> members = part[3].isEmpty() ? List.of() : java.util.Arrays.stream(part[3].split(\";\"))",
              "                .map(m -> {",
              "                    int a = m.indexOf(':');",
              "                    int b = m.indexOf(':', a + 1);",
              "                    int c = m.lastIndexOf(':');",
              "                    String java = m.substring(a + 1, b);",
              '                    return new Member(m.substring(0, a), java.equals("-") ? null : java, m.substring(b + 1, c),',
              '                        m.substring(c + 1).equals("1"));',
              "                }).toList();",
              '            types.put(part[0], new Type(part[0], part[1].equals("-") ? null : part[1], part[2], members));',
              "        }",
              "        TYPES = java.util.Collections.unmodifiableMap(types);",
              "        Map<String, List<String>> unions = new LinkedHashMap<>();",
              "        for (String row : UNION_ROWS) {",
              '            String[] part = row.split("#", -1);',
              '            unions.put(part[0], List.of(part[1].split(",")));',
              "        }",
              "        UNIONS = java.util.Collections.unmodifiableMap(unions);",
              "        Map<String, String> enums = new LinkedHashMap<>();",
              "        for (String row : ENUM_ROWS) {",
              '            String[] part = row.split("#", -1);',
              "            enums.put(part[0], part[1]);",
              "        }",
              "        ENUMS = java.util.Collections.unmodifiableMap(enums);",
              "    }",
              "}", ""]
    return "\n".join(lines)


def emit_package(model: Model, schema: str, grammar: str) -> dict[str, str]:
    from .emit_typescript import all_roots
    names = closure(model, all_roots(model))
    assert len(names) == model.defs_total
    program_def = next(p.type.name for p in model.node("document").props
                       if p.json == "program" and isinstance(p.type, NodeRef))
    header = PACKAGE_HEADER.format(schema=schema, grammar=grammar, version=model.ir_version, package=NODES_PACKAGE)
    files: dict[str, str] = {}
    for e in model.enums:
        files[NODES_DIR + naming.java_type(e.name) + ".java"] = header + _package_enum(naming.java_type(e.name),
                                                                                      e.values, e.name)
    for union in model.unions:
        files[NODES_DIR + naming.java_type(union.name) + ".java"] = header + _package_union(
            naming.java_type(union.name), union.members, union.name)
    for node in model.nodes:
        files[NODES_DIR + naming.java_type(node.name) + ".java"] = header + _package_node(node, program_def,
                                                                                         model.ir_version)
    assert len(files) == len(names), "two $defs share a Java file name"
    files[NODES_DIR + "Schema.java"] = header + _schema(model, program_def)
    return files
