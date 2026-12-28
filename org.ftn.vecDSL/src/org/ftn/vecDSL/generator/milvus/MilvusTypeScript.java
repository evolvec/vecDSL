package org.ftn.vecDSL.generator.milvus;

import static org.ftn.vecDSL.generator.code.Syntax.camel;
import static org.ftn.vecDSL.generator.code.Syntax.number;
import static org.ftn.vecDSL.generator.code.Syntax.pascal;
import static org.ftn.vecDSL.generator.code.Syntax.quote;

import java.util.ArrayList;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.Set;
import java.util.TreeSet;
import java.util.regex.Pattern;
import java.util.stream.Collectors;

import org.ftn.vecDSL.generator.Refusals;
import org.ftn.vecDSL.generator.code.Code.Call;
import org.ftn.vecDSL.generator.code.Code.Entries;
import org.ftn.vecDSL.generator.code.Code.Env;
import org.ftn.vecDSL.generator.code.Code.Expr;
import org.ftn.vecDSL.generator.code.Code.Fail;
import org.ftn.vecDSL.generator.code.Code.Filter;
import org.ftn.vecDSL.generator.code.Code.Flag;
import org.ftn.vecDSL.generator.code.Code.Items;
import org.ftn.vecDSL.generator.code.Code.Let;
import org.ftn.vecDSL.generator.code.Code.Make;
import org.ftn.vecDSL.generator.code.Code.Nil;
import org.ftn.vecDSL.generator.code.Code.Num;
import org.ftn.vecDSL.generator.code.Code.Param;
import org.ftn.vecDSL.generator.code.Code.Ref;
import org.ftn.vecDSL.generator.code.Code.Return;
import org.ftn.vecDSL.generator.code.Code.Run;
import org.ftn.vecDSL.generator.code.Code.Sparse;
import org.ftn.vecDSL.generator.code.Code.Stmt;
import org.ftn.vecDSL.generator.code.Code.Sym;
import org.ftn.vecDSL.generator.code.Code.Text;
import org.ftn.vecDSL.generator.code.Code.When;
import org.ftn.vecDSL.generator.code.Program;
import org.ftn.vecDSL.generator.code.Syntax;
import org.ftn.vecDSL.generator.common.ShapeSpec;
import org.ftn.vecDSL.generator.common.Unsupported;

/** TypeScript on Node.js with the Milvus Node SDK (@zilliz/milvus2-sdk-node). */
public final class MilvusTypeScript implements MilvusPrinter {

	static final String RUNTIME = "vecdslMilvusRuntime";

	private static final Pattern IDENTIFIER = Pattern.compile("[A-Za-z_$][A-Za-z0-9_$]*");
	private static final Set<String> CLIENTLESS = Set.of("hits", "grouped", "read_records", "time_value", "example_ids", "shape", "lexical_highlighter",
			"external_spec");
	/** Members the program class declares itself, besides the statements' methods. */
	private static final Set<String> MEMBERS = Set.of("client", "close", "constructor");
	private static final Set<String> KEYWORDS = Set.of("break", "case", "catch", "class", "const", "continue",
			"debugger", "default", "delete", "do", "else", "enum", "export", "extends", "false", "finally", "for",
			"function", "if", "import", "in", "instanceof", "new", "null", "return", "super", "switch", "this", "throw",
			"true", "try", "typeof", "var", "void", "while", "with", "yield", "let", "static", "implements",
			"interface", "package", "private", "protected", "public", "await", "rt", "client");
	private static final Map<String, String> PARAMETER_TYPES = Map.of("vector", "number[]", "sparse_vector",
			"Record<number, number>", "multi_vector", "number[][]", "text", "string", "int", "number", "float", "number",
			"bool", "boolean", "string_list", "string[]", "records", "Record<string, unknown>[]", "json", "unknown");
	private static final Map<String, String> DATA_TYPES = Map.ofEntries(Map.entry("INT64", "Int64"),
			Map.entry("INT8", "Int8"), Map.entry("FLOAT", "Float"), Map.entry("DOUBLE", "Double"),
			Map.entry("BOOL", "Bool"), Map.entry("VARCHAR", "VarChar"), Map.entry("TIMESTAMPTZ", "Timestamptz"),
			Map.entry("JSON", "JSON"), Map.entry("ARRAY", "Array"), Map.entry("STRUCT", "Struct"), Map.entry("GEOMETRY", "Geometry"),
			Map.entry("FLOAT_VECTOR", "FloatVector"), Map.entry("FLOAT16_VECTOR", "Float16Vector"),
			Map.entry("BFLOAT16_VECTOR", "BFloat16Vector"), Map.entry("INT8_VECTOR", "Int8Vector"),
			Map.entry("BINARY_VECTOR", "BinaryVector"), Map.entry("SPARSE_FLOAT_VECTOR", "SparseFloatVector"));

	private final Set<String> imports = new TreeSet<>();

	@Override
	public String language() {
		return "typescript";
	}

	@Override
	public Map<String, String> files(Program program, MilvusManifest manifest) {
		Map<String, String> files = new LinkedHashMap<>();
		String module = camel(program.name());
		files.put("src/" + module + ".ts", module(program, manifest));
		files.put("src/" + RUNTIME + ".ts", manifest.render("typescript/" + RUNTIME + ".ts"));
		files.put("src/" + ShapeSpec.moduleFile(language()), ShapeSpec.module(language()));
		files.put("package.json", packageJson(program, manifest, module));
		files.put("tsconfig.json", manifest.render("typescript/tsconfig.json"));
		return files;
	}

	private String packageJson(Program program, MilvusManifest manifest, String module) {
		return String.join("\n", "{", "  \"name\": " + quote(String.join("-", org.ftn.vecDSL.generator.code.Syntax.words(program.name()))) + ",",
				"  \"version\": " + quote(program.version() == null ? "1.0.0" : semver(program.version())) + ",",
				"  \"private\": true,", "  \"description\": " + quote("Generated by vecDSL for " + manifest.product()) + ",",
				"  \"main\": \"dist/" + module + ".js\",", "  \"engines\": { \"node\": " + quote(">=" + manifest.get("node.min")) + " },",
				"  \"scripts\": {", "    \"build\": \"tsc\",", "    \"start\": \"node dist/" + module + ".js\"", "  },",
				"  \"dependencies\": {",
				"    " + quote(manifest.get("sdk.typescript.package")) + ": " + quote("~" + manifest.get("sdk.typescript.version")),
				"  },", "  \"devDependencies\": {",
				"    \"@types/node\": " + quote("^" + manifest.get("types.node.version")) + ",",
				"    \"typescript\": " + quote("~" + manifest.get("typescript.version")), "  }", "}", "");
	}

	private static String semver(String version) {
		String[] parts = version.split("\\.");
		List<String> numbers = new ArrayList<>();
		for (int i = 0; i < 3; i++) {
			numbers.add(i < parts.length && parts[i].matches("\\d+") ? parts[i] : "0");
		}
		return String.join(".", numbers);
	}

	String module(Program program, MilvusManifest manifest) {
		imports.clear();
		imports.add("MilvusClient");
		parameterTypes = program.parameters().stream()
				.collect(Collectors.toMap(Program.Parameter::name, Program.Parameter::type));
		String className = pascal(program.name());
		List<String> methods = program.methods().stream().map(this::method).toList();
		List<String> sections = new ArrayList<>();
		sections.add(header(program, manifest));
		sections.add(String.join("\n", "import { " + String.join(", ", imports) + " } from "
				+ quote(manifest.get("sdk.typescript.package")) + ";", "import * as rt from \"./" + RUNTIME + "\";"));
		sections.add(parametersType(program, className));
		sections.add(connect(program));
		List<String> members = new ArrayList<>();
		members.add("constructor(readonly client: MilvusClient) {}");
		members.add(String.join("\n", "static async open(client?: MilvusClient): Promise<" + className + "> {",
				"  const connected = client ?? (await connect());", "  await rt.checkServer(connected);",
				"  return new " + className + "(connected);", "}"));
		members.add("async close(): Promise<void> {\n  await this.client.closeConnection();\n}");
		members.addAll(methods);
		sections.add("export class " + className + " {\n" + indent2(String.join("\n\n", members)) + "\n}");
		sections.add(run(program, className));
		sections.add(main(program));
		return String.join("\n\n", sections) + "\n";
	}

	private String header(Program program, MilvusManifest manifest) {
		List<String> lines = new ArrayList<>();
		lines.add("Generated by vecDSL from script " + program.name()
				+ (program.version() == null ? "" : " version " + program.version()) + ".");
		if (program.description() != null) {
			lines.add(program.description());
		}
		lines.add("");
		lines.add("Target: " + manifest.product() + " standalone (docker compose up -d) through "
				+ manifest.get("sdk.typescript.package") + " " + manifest.get("sdk.typescript.version") + ", Node.js >= "
				+ manifest.get("node.min") + ".");
		lines.add("Set " + URI_VARIABLE + " to use another deployment.");
		return "/**\n" + lines.stream().map(line -> (" * " + line.replace("*/", "* /")).stripTrailing())
				.collect(Collectors.joining("\n")) + "\n */";
	}

	private String parametersType(Program program, String className) {
		List<String> fields = program.parameters().stream()
				.map(p -> ident(p.name()) + "?: " + PARAMETER_TYPES.getOrDefault(p.type(), "unknown") + ";").toList();
		return "export interface " + className + "Parameters {\n" + indent2(String.join("\n", fields)) + "\n}";
	}

	private String connect(Program program) {
		Program.Connection connection = program.connection();
		List<String> options = new ArrayList<>();
		options.add("address: process.env." + URI_VARIABLE + " ?? " + quote(connection.uri()));
		if (connection.token() != null) {
			options.add("token: " + expr(connection.token()));
		}
		if (connection.user() != null) {
			options.add("username: " + quote(connection.user()));
		}
		if (connection.password() != null) {
			options.add("password: " + expr(connection.password()));
		}
		if (connection.database() != null) {
			options.add("database: " + quote(connection.database()));
		}
		if (connection.timeoutSeconds() != null) {
			options.add("timeout: " + number(connection.timeoutSeconds() * 1000));
		}
		return "export async function connect(): Promise<MilvusClient> {\n  return rt.connect("
				+ object(options).replace("\n", "\n  ") + ");\n}";
	}

	private String method(Program.Method method) {
		List<String> body = new ArrayList<>();
		for (String feature : method.serverFeatures()) {
			body.add("await rt.requireServer(this.client, " + quote(feature) + ");");
		}
		try {
			for (Stmt statement : method.body()) {
				body.add(statement(statement));
			}
		} catch (Unsupported e) {
			Refusals.refused(method.name(), language(), e.getMessage());
			body.clear();
			body.add(fail(e.getMessage()));
		}
		String parameters = method.parameters().stream()
				.map(p -> ident(p) + ": " + PARAMETER_TYPES.getOrDefault(parameterType(p), "unknown"))
				.collect(Collectors.joining(", "));
		String doc = method.notes().isEmpty() ? ""
				: "/** Ignored on Milvus: " + String.join(", ", method.notes()).replace("*/", "* /") + ". */\n";
		return doc + "async " + member(method.name()) + "(" + parameters + ") {"
				+ (body.isEmpty() ? "" : "\n" + indent2(String.join("\n", body))) + "\n}";
	}

	private Map<String, String> parameterTypes = Map.of();

	private String parameterType(String name) {
		return parameterTypes.getOrDefault(name, "json");
	}

	private String statement(Stmt statement) {
		return switch (statement) {
		case Let let -> "const " + ident(let.name()) + " = " + expr(let.value()) + ";";
		case Run run -> expr(run.value()) + ";";
		case Return ret -> "return " + expr(ret.value()) + ";";
		case When when -> "if (" + (when.negated() ? "!" : "") + expr(when.condition()) + ") {\n"
				+ indent2(when.body().stream().map(this::statement).collect(Collectors.joining("\n"))) + "\n}";
		case Fail fail -> fail(fail.feature());
		};
	}

	private String fail(String feature) {
		return "return rt.unsupported(" + quote(VENDOR) + ", " + quote(feature) + ");";
	}

	String expr(Expr expr) {
		return switch (expr) {
		case Text text -> quote(text.value());
		case Num num -> num.exact() == null ? number(num.value()) : num.exact() + "n";
		case Flag flag -> String.valueOf(flag.value());
		case Nil nil -> "null";
		case Items items -> wrap2("[", items.items().stream().map(this::expr).toList(), "]");
		case Entries entries -> object(entries.entries().entrySet().stream()
				.map(e -> key(e.getKey()) + ": " + expr(e.getValue())).toList());
		case Sparse sparse -> sparse.weights().entrySet().stream().map(e -> e.getKey() + ": " + number(e.getValue()))
				.collect(Collectors.joining(", ", "{ ", " }"));
		case Param param -> ident(param.name());
		case Env env -> "rt.env(" + quote(env.variable()) + ")";
		case Ref ref -> ident(ref.name());
		case Sym sym -> symbol(sym);
		case Filter filter -> filter.values().isEmpty() ? quote(filter.template())
				: "rt.expr(" + quote(filter.template()) + ", " + object(filter.values().entrySet().stream()
						.map(e -> key(e.getKey()) + ": " + expr(e.getValue())).toList()) + ")";
		case Call call -> call(call);
		case Make make -> make(make);
		};
	}

	private String symbol(Sym sym) {
		return switch (sym.type()) {
		case "DataType" -> {
			imports.add("DataType");
			yield "DataType." + DATA_TYPES.getOrDefault(sym.name(), sym.name());
		}
		case "FunctionType" -> {
			imports.add("FunctionType");
			yield "FunctionType." + sym.name();
		}
		case "ConsistencyLevel" -> {
			imports.add("ConsistencyLevelEnum");
			yield "ConsistencyLevelEnum." + sym.name();
		}
		default -> throw Unsupported.of(sym.type() + " constants in TypeScript");
		};
	}

	private String call(Call call) {
		return switch (call.target()) {
		case CLIENT -> clientCall(call.op(), call.args());
		case RUNTIME -> "await rt." + camel(call.op()) + "("
				+ (CLIENTLESS.contains(call.op()) ? "" : "this.client, ") + expr(call.args()) + ")";
		case SELF -> "await this." + member(call.op()) + "()";
		};
	}

	private String clientCall(String op, Entries args) {
		Map<String, String> request = new LinkedHashMap<>();
		String method = camel(op);
		switch (op) {
		case "create_collection" -> createCollection(args, request);
		case "create_index" -> {
			return "rt.ok(await this.client.createIndex(" + wrap2("[", ((Items) args.get("index_params")).items().stream()
					.map(index -> {
						Map<String, String> fields = new LinkedHashMap<>();
						fields.put("collection_name", expr(args.get("collection_name")));
						((Make) index).args().entries().forEach((key, value) -> fields.put(key, expr(value)));
						return object(fields);
					}).toList(), "]") + "))";
		}
		case "rename_collection" -> {
			request.put("collection_name", expr(args.get("old_name")));
			request.put("new_collection_name", expr(args.get("new_name")));
		}
		case "add_collection_field" -> {
			request.put("collection_name", expr(args.get("collection_name")));
			request.put("field", field(((Make) args.get("field")).args(), false));
		}
		case "flush" -> {
			method = "flushSync";
			request.put("collection_names", "[" + expr(args.get("collection_name")) + "]");
		}
		case "search" -> search(args, request);
		case "hybrid_search" -> hybridSearch(args, request);
		default -> args.entries().forEach((key, value) -> put(request, key, value));
		}
		String call = "await this.client." + method + "(" + object(request) + ")";
		return op.equals("search") || op.equals("hybrid_search") ? call : "rt.ok(" + call + ")";
	}

	private void createCollection(Entries args, Map<String, String> request) {
		Entries schema = ((Make) args.get("schema")).args();
		boolean autoId = schema.has("auto_id");
		request.put("collection_name", expr(args.get("collection_name")));
		if (schema.has("description")) {
			request.put("description", expr(schema.get("description")));
		}
		if (schema.has("enable_dynamic_field")) {
			request.put("enable_dynamic_field", expr(schema.get("enable_dynamic_field")));
		}
		// a collection derived from an external source (MAPPING.md note 15)
		for (String key : List.of("external_source", "external_spec")) {
			if (schema.has(key)) {
				request.put(key, expr(schema.get(key)));
			}
		}
		request.put("fields", wrap2("[", ((Items) schema.get("fields")).items().stream()
				.map(f -> field(((Make) f).args(), autoId)).toList(), "]"));
		if (schema.has("functions")) {
			request.put("functions", expr(schema.get("functions")));
		}
		request.put("index_params", wrap2("[", ((Items) args.get("index_params")).items().stream()
				.map(index -> expr(((Make) index).args())).toList(), "]"));
		args.entries().forEach((key, value) -> {
			switch (key) {
			case "collection_name", "schema", "index_params" -> {
			}
			case "consistency_level" -> request.put(key, quote(((Sym) value).name()));
			case "num_shards" -> request.put("shards_num", expr(value));
			default -> put(request, key, value);
			}
		});
	}

	private String field(Entries args, boolean autoId) {
		Map<String, String> field = new LinkedHashMap<>();
		args.entries().forEach((key, value) -> {
			switch (key) {
			case "field_name" -> field.put("name", expr(value));
			case "datatype" -> field.put("data_type", expr(value));
			case "struct_fields" -> field.put("fields", wrap2("[", ((Items) value).items().stream()
					.map(member -> field(((Make) member).args(), false)).toList(), "]"));
			case "is_primary" -> {
				field.put("is_primary_key", expr(value));
				if (autoId) {
					field.put("autoID", "true");
				}
			}
			// the SDK takes an INT64 default as text; it cannot serialize a BigInt
			case "default_value" -> field.put(key, value instanceof Num num && num.exact() != null ? quote(num.exact()) : expr(value));
			default -> field.put(key, expr(value));
			}
		});
		return object(field);
	}

	private void search(Entries args, Map<String, String> request) {
		args.entries().forEach((key, value) -> {
			switch (key) {
			case "search_params" -> ((Entries) value).entries().forEach((name, param) -> request.put(name, expr(param)));
			case "ranker" -> request.put("rerank", expr(value));
			case "timeout" -> request.put("timeout", number(((Num) value).value() * 1000));
			default -> put(request, key, value);
			}
		});
	}

	private void hybridSearch(Entries args, Map<String, String> request) {
		imports.add("HybridSearchSingleReq");
		args.entries().forEach((key, value) -> {
			switch (key) {
			case "reqs" -> request.put("data", wrap2("[", ((Items) value).items().stream().map(leg -> {
				Map<String, String> fields = new LinkedHashMap<>();
				((Make) leg).args().entries().forEach((name, field) -> {
					switch (name) {
					case "data" -> fields.put("data", expr(((Items) field).items().get(0)));
					case "param" -> ((Entries) field).entries().forEach((param, setting) -> fields.put(param, expr(setting)));
					default -> fields.put(name, expr(field));
					}
				});
				return object(fields) + " as HybridSearchSingleReq";
			}).toList(), "]"));
			case "ranker" -> request.put("rerank", expr(value));
			default -> put(request, key, value);
			}
		});
		if (request.containsKey("group_by_field") && args.get("ranker") instanceof Make ranker && "Ranker".equals(ranker.type())) {
			request.put("rerank", groupedRanker(ranker.args(), request));
		}
	}

	/**
	 * The ranker of a grouped hybrid search in the SDK's RerankerObj form. Node SDK 3.0.6 copies only round_decimal, limit and
	 * offset into the fused request's rank_params when the reranker is a Function, so group_by_field never reaches the fusion
	 * (pymilvus sends it there); a RerankerObj has every key copied into rank_params (utils/Search.js, convertRerankParams).
	 */
	private String groupedRanker(Entries ranker, Map<String, String> request) {
		imports.add("RerankerObj");
		Map<String, String> params = new LinkedHashMap<>();
		ranker.entries().forEach((key, value) -> {
			if (!List.of("strategy", "name", "field").contains(key)) {
				params.put(key, expr(value));
			}
		});
		Map<String, String> legacy = new LinkedHashMap<>();
		legacy.put("strategy", quote(((Text) ranker.get("strategy")).value()));
		legacy.put("params", object(params));
		legacy.put("group_by_field", request.get("group_by_field"));
		if (request.containsKey("group_size")) {
			legacy.put("group_size", request.get("group_size"));
		}
		return object(legacy) + " as RerankerObj";
	}

	private void put(Map<String, String> request, String key, Expr value) {
		if (key.equals("extensions")) {
			((Entries) value).entries().forEach((name, extension) -> request.put(name, expr(extension)));
		} else {
			request.put(key, expr(value));
		}
	}

	private String make(Make make) {
		Entries args = make.args();
		return switch (make.type()) {
		case "Vector" -> expr(args.get("value"));
		case "Function" -> {
			Map<String, String> function = new LinkedHashMap<>();
			args.entries().forEach((key, value) -> function.put(key.equals("function_type") ? "type" : key, expr(value)));
			function.putIfAbsent("params", "{}");
			yield object(function);
		}
		case "Ranker" -> ranker(args);
		default -> throw Unsupported.of(make.type() + " values in TypeScript");
		};
	}

	private String ranker(Entries args) {
		imports.add("FunctionType");
		String strategy = ((Text) args.get("strategy")).value();
		Map<String, String> params = new LinkedHashMap<>();
		params.put("reranker", quote(strategy));
		args.entries().forEach((key, value) -> {
			if (!List.of("strategy", "name", "field").contains(key)) {
				params.put(key, expr(value));
			}
		});
		Map<String, String> function = new LinkedHashMap<>();
		function.put("name", args.has("name") ? expr(args.get("name")) : quote(strategy));
		function.put("type", "FunctionType.RERANK");
		function.put("input_field_names", args.has("field") ? "[" + expr(args.get("field")) + "]" : "[]");
		function.put("params", object(params));
		return object(function);
	}

	private String run(Program program, String className) {
		List<String> body = new ArrayList<>();
		List<String> defaults = program.parameters().stream().filter(p -> p.defaultValue() != null)
				.map(p -> ident(p.name()) + ": " + expr(p.defaultValue())).toList();
		List<String> entries = new ArrayList<>(defaults);
		entries.add("...parameters");
		body.add("const values: " + className + "Parameters = " + object(entries) + ";");
		List<String> required = program.parameters().stream().filter(p -> p.defaultValue() == null)
				.map(p -> quote(ident(p.name()))).toList();
		if (!required.isEmpty()) {
			body.add("const missing = " + wrap2("[", required, "]") + ".filter((name) => values[name as keyof "
					+ className + "Parameters] === undefined);");
			body.add("if (missing.length > 0) {\n  throw new TypeError(`missing program parameters: ${missing.join(\", \")}`);\n}");
		}
		body.add("const program = await " + className + ".open(client);");
		List<String> calls = program.methods().stream().filter(m -> !m.helper())
				.map(m -> camel(m.name()) + ": await program." + member(m.name()) + "(" + m.parameters().stream()
						.map(p -> "values." + ident(p) + "!").collect(Collectors.joining(", ")) + ")")
				.toList();
		body.add("try {\n" + indent2("return " + object(calls) + ";") + "\n} finally {\n"
				+ "  if (client === undefined) {\n    await program.close();\n  }\n}");
		return "export async function run(parameters: " + className + "Parameters = {}, client?: MilvusClient) {\n"
				+ indent2(String.join("\n", body)) + "\n}";
	}

	private String main(Program program) {
		String names = wrap2("[", program.parameters().stream().map(p -> quote(ident(p.name()))).toList(), "]");
		String aliases = object(program.parameters().stream()
				.map(p -> quote(p.name()) + ": " + quote(ident(p.name()))).toList());
		return String.join("\n", "function parse(argv: string[]): Record<string, unknown> {",
				"  const names: string[] = " + names + ";",
				"  const aliases: Record<string, string> = " + aliases.replace("\n", "\n  ") + ";",
				"  const parameters: Record<string, unknown> = {};", "  for (const argument of argv) {",
				"    const separator = argument.indexOf(\"=\");", "    if (separator < 0) {",
				"      throw new TypeError(`expected name=value, got ${argument}`);", "    }",
				"    const given = argument.slice(0, separator);", "    const name = aliases[given] ?? given;",
				"    if (!names.includes(name)) {", "      throw new TypeError(`unknown program parameter: ${given}`);",
				"    }", "    const raw = argument.slice(separator + 1);", "    try {",
				"      parameters[name] = JSON.parse(raw);", "    } catch {", "      parameters[name] = raw;", "    }",
				"  }", "  return parameters;", "}", "", "if (require.main === module) {",
				"  run(parse(process.argv.slice(2)))",
				"    .then((result) => console.log(JSON.stringify(result, rt.jsonReplacer, 2)))",
				"    .catch((error: unknown) => {", "      console.error(error);", "      process.exitCode = 1;",
				"    });", "}");
	}

	private static String object(List<String> entries) {
		return wrap2("{ ", entries, " }");
	}

	private static String object(Map<String, String> entries) {
		return object(entries.entrySet().stream().map(e -> key(e.getKey()) + ": " + e.getValue()).toList());
	}

	private static String key(String name) {
		return IDENTIFIER.matcher(name).matches() ? name : quote(name);
	}

	/** Two-space indented variant of Syntax.wrap, matching common TypeScript style. */
	private static String wrap2(String open, List<String> items, String close) {
		String flat = open + String.join(", ", items) + close;
		if (flat.length() <= 100 && !flat.contains("\n")) {
			return items.isEmpty() ? open.strip() + close.strip() : flat;
		}
		return open.strip() + "\n" + items.stream().map(item -> indent2(item) + ",").collect(Collectors.joining("\n"))
				+ "\n" + close.strip();
	}

	private static String indent2(String code) {
		return code.lines().map(line -> line.isBlank() ? "" : "  " + line).collect(Collectors.joining("\n"));
	}

	private static String member(String name) {
		return Syntax.member(camel(name), Set.of(), MEMBERS);
	}

	static String ident(String name) {
		String camel = camel(name);
		return KEYWORDS.contains(camel) ? camel + "_" : camel;
	}
}
