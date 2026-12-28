package org.ftn.vecdsl.vdbc.core;

import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.ArrayList;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.Optional;
import java.util.concurrent.CountDownLatch;
import java.util.concurrent.atomic.AtomicReference;
import java.util.function.Function;

import org.ftn.vecdsl.vdbc.Capabilities;
import org.ftn.vecdsl.vdbc.Connection;
import org.ftn.vecdsl.vdbc.CoverageRow;
import org.ftn.vecdsl.vdbc.Diagnostic;
import org.ftn.vecdsl.vdbc.ExecutionResult;
import org.ftn.vecdsl.vdbc.Hit;
import org.ftn.vecdsl.vdbc.Listener;
import org.ftn.vecdsl.vdbc.ParameterInfo;
import org.ftn.vecdsl.vdbc.PreparedProgram;
import org.ftn.vecdsl.vdbc.PreparedStatement;
import org.ftn.vecdsl.vdbc.Registry;
import org.ftn.vecdsl.vdbc.SparseVector;
import org.ftn.vecdsl.vdbc.StatementInfo;
import org.ftn.vecdsl.vdbc.StatementResult;
import org.ftn.vecdsl.vdbc.Vdbc;
import org.ftn.vecdsl.vdbc.VdbcException;
import org.ftn.vecdsl.vdbc.spi.RawResult;
import org.ftn.vecdsl.vdbc.spi.Spi;

/**
 * The unit tests of the Java core, a main-class runner (no test framework: the build is javac alone). One
 * line per case and a summary; exit status 1 when a case failed. The repository root is the system property
 * vecdsl.root; the toolchain jar is on the class path.
 */
public final class CoreTests {

	private int passed;
	private int failed;
	private int skipped;
	private final Path root;
	private final CoreRegistry registry = CoreRegistry.instance();

	private CoreTests(Path root) {
		this.root = root;
	}

	interface Body {
		void run() throws Exception;
	}

	private void check(String name, Body body) {
		try {
			body.run();
			passed++;
			System.out.println("ok   " + name);
		} catch (Throwable e) {
			failed++;
			System.out.println("FAIL " + name + ": " + e);
			e.printStackTrace(System.out);
		}
	}

	private void skip(String name, String reason) {
		skipped++;
		System.out.println("skip " + name + ": " + reason);
	}

	static void require(boolean condition, String message) {
		if (!condition) {
			throw new AssertionError(message);
		}
	}

	static VdbcException raises(String code, Body body) throws Exception {
		try {
			body.run();
		} catch (VdbcException e) {
			require(code.equals(e.getCode()), "raised " + e.getCode() + " (" + e.getMessage() + "), expected " + code);
			require(!e.getDiagnostics().isEmpty() && e.getDiagnostics().get(0).detail() != null,
					"an error without a diagnostic with detail");
			return e;
		}
		throw new AssertionError("nothing raised, expected " + code);
	}

	private String sample(String name) throws Exception {
		return Files.readString(root.resolve("spec/conformance/" + name + "/program.vecDSL"), StandardCharsets.UTF_8);
	}

	private String tck(String name) throws Exception {
		return Files.readString(root.resolve("vdbc-tck/programs/" + name), StandardCharsets.UTF_8);
	}

	@SuppressWarnings("unchecked")
	private String expectedHash(String name) throws Exception {
		Map<String, Object> program = Json.parseObject(Files.readString(
				root.resolve("vdbc-tck/expected/" + name + "/program.json"), StandardCharsets.UTF_8));
		return String.valueOf(program.get("irHash"));
	}

	private void run(Path cache) throws Exception {
		// ---------------------------------------------------------------- binary32 binding
		binary32(root);
		// ---------------------------------------------------------------- registry and URLs
		check("Registry.get() is the core's registry (ServiceLoader), VDBC version 0.1", () -> {
			require(Registry.get() instanceof CoreRegistry, "Registry.get() is " + Registry.get().getClass());
			require(Vdbc.VERSION.equals(Core.VDBC_VERSION), "VDBC version");
		});
		check("core options: fixed on first use, the same values again are accepted, others raise VI000", () -> {
			Registry.get().configure(new Registry.CoreOptions(cache, null));
			Registry.get().configure(new Registry.CoreOptions(cache, null));
			raises("VI000", () -> Registry.get().configure(new Registry.CoreOptions(cache.resolve("other"), null)));
		});
		check("URLs: not a VDBC URL is VN000, an unknown vendor VC005, a secret in the URL or options VN002", () -> {
			raises("VN000", () -> registry.connect("jdbc:duckdb:", Map.of(), null));
			raises("VC005", () -> registry.connect("vecdsl:novendor:x", Map.of(), null));
			raises("VN002", () -> registry.connect("vecdsl:qdrant:http://u:secret@localhost:6333", Map.of(), null));
			raises("VN002", () -> registry.connect("vecdsl:qdrant:http://localhost:6333", Map.of("apiKey", "s"), null));
			raises("VN002", () -> registry.connect("vecdsl:qdrant:http://localhost:6333", Map.of("password", "s"), null));
			try (Connection c = registry.connect("vecdsl:qdrant:http://localhost:6333", Map.of("apiKeyEnv", "X"),
					null)) {
				require(c.target().equals("qdrant"), "target");
			}
		});
		check("drivers: none on the class path; driver(vendor) raises VC005; a level-Core connection for a vendor", () -> {
			require(registry.drivers().isEmpty(), "drivers " + registry.drivers());
			raises("VC005", () -> registry.driver("duckdb"));
			try (Connection c = registry.connect("vecdsl:duckdb::memory:", Map.of(), null)) {
				require(c.capabilities().features().isEmpty(), "features at level Core");
				raises("VN004", () -> c.unwrap(Object.class));
			}
			Object client = new Object();
			try (Connection c = registry.wrap(client, "lancedb", Map.of(), null)) {
				require(c.unwrap(Object.class) == client, "unwrap of a level-Core wrap");
			}
		});

		// ---------------------------------------------------------------- prepare (text)
		String demo = sample("duckdb_demo");
		check("prepare: duckdb_demo, 14 statements in document order, IR hash of the TCK, kinds of SPEC 6.5", () -> {
			PreparedImpl p = (PreparedImpl) registry.prepare(demo, "duckdb");
			require(p.statements().size() == 14, "statements " + p.statements().size());
			require(p.irHash().equals(expectedHash("duckdb_demo")), "IR hash " + p.irHash());
			require(p.statement("connectLocal").kind() == StatementResult.Kind.SKIPPED, "connection statement kind");
			require(p.statement("similar").kind() == StatementResult.Kind.ROWS, "similar");
			require(p.statement("seed").kind() == StatementResult.Kind.COUNT, "seed");
			require(p.statement("cheapBooks").kind() == StatementResult.Kind.VALUE, "cheapBooks");
			require(p.statement("dropOld").kind() == StatementResult.Kind.DONE, "dropOld");
			require(p.statement("similar").parameters().equals(List.of("queryVector", "maxPrice")), "parameters");
			require(p.diagnostics().isEmpty(), "diagnostics " + p.diagnostics());
			require(p.ir().get("vecdsl-ir") != null, "ir()");
		});
		check("prepare: parameters with types and defaults; scoreInfo; columns", () -> {
			PreparedImpl p = (PreparedImpl) registry.prepare(demo, "duckdb");
			ParameterInfo maxPrice = p.parameters().stream().filter(x -> x.name().equals("maxPrice")).findFirst()
					.orElseThrow();
			require(maxPrice.type() == ParameterInfo.ParamType.FLOAT && maxPrice.hasDefault()
					&& Long.valueOf(60).equals(maxPrice.defaultValue()), "maxPrice " + maxPrice);
			var score = p.scoreInfo(p.statement("similar").index());
			require(score != null && "similarity".equals(score.form()) && Boolean.TRUE.equals(score.higherIsBetter())
					&& score.bounded() && score.rangeMin() == -1.0 && score.rangeMax() == 1.0
					&& "cosine".equals(score.metric()), "score " + score);
			require(p.scoreInfo(p.statement("browse").index()) == null, "scroll has no score");
			require(!p.columns("similar").isEmpty(), "columns");
		});
		check("prepare: provenance entries carry the index SHA-256 of coverage()", () -> {
			PreparedProgram p = registry.prepare(demo, "duckdb");
			String sha = registry.capabilities("duckdb").coverage().sha256();
			for (StatementInfo s : p.statements()) {
				for (var e : s.provenance()) {
					require(sha.equals(e.coverage().indexSha256()), "sha " + e.coverage().indexSha256());
					require(e.irPath().startsWith("/methods/" + s.index()), "irPath " + e.irPath());
				}
			}
		});
		check("prepare: VP000, VV001, VV000 with the toolchain's code as detail, VC004", () -> {
			VdbcException e = raises("VP000", () -> registry.prepare("script broken\nx: drop\n", "duckdb"));  // vecdsl-lint: ignore (broken on purpose)
			require(e instanceof VdbcException.Prepare, "class " + e.getClass());
			require(e.getDiagnostics().get(0).source() == Diagnostic.Source.PARSER, "source");
			e = raises("VV001", () -> registry.prepare(sample("linking_unknown_field"), "duckdb"));
			require(Pipeline.LINKING.equals(e.getDiagnostics().get(0).detail()), "detail");
			e = raises("VV000", () -> registry.prepare(sample("wf_recall_one"), "duckdb"));
			require("wf.recall.one".equals(e.getDiagnostics().get(0).detail()), "detail "
					+ e.getDiagnostics().get(0).detail());
			raises("VC004", () -> registry.prepare(demo, "lancedb"));
		});
		check("prepare: VC001 on LanceDB is a warning attributed to createProducts with its coverage row", () -> {
			PreparedProgram p = registry.prepare(Adapterless.withTargets(demo, "lancedb"), "lancedb");
			Diagnostic d = p.diagnostics().stream().filter(x -> x.code().equals("VC001")).findFirst().orElseThrow();
			require(d.severity() == Diagnostic.Severity.WARNING && "createProducts".equals(d.statementLabel()),
					"VC001 " + d);
			require(d.coverage() != null && d.construct() != null, "coverage row of VC001");
			require(!p.report().runnable(), "report runnable");
		});
		check("prepare: VC002 for a pending construct, VC006 under deny and warn, VN002 for a secret literal", () -> {
			// No shipped row is pending; a child JVM whose toolchain and core read the synthetic coverage
			// index of the TCK (vdbc-tck/tools/pending_fixture.py: Qdrant's Snapshot.scope pending) prepares T-PREP-4
			String shipped = Files.readString(root.resolve("org.ftn.vecDSL/src/org/ftn/vecDSL/coverage/index/qdrant.json"), StandardCharsets.UTF_8);
			int row = shipped.indexOf("\"construct\": \"Snapshot.scope\"");
			int none = shipped.indexOf("\"pending\": \"none\"", row);
			require(row > 0 && none > row, "the shipped Snapshot.scope row of Qdrant");
			Path folder = Files.createTempDirectory("vdbc-pending-fixture-");
			Files.writeString(folder.resolve("qdrant.json"), shipped.substring(0, none) + "\"pending\": \"construct\""
					+ shipped.substring(none + "\"pending\": \"none\"".length()), StandardCharsets.UTF_8);
			ProcessBuilder child = new ProcessBuilder(Path.of(System.getProperty("java.home"), "bin", "java").toString(),
					"-Dvecdsl.root=" + root, "-cp", System.getProperty("java.class.path"), CoreTests.class.getName(), "--pending-fixture",
					root.resolve("vdbc-tck/programs/T-PREP-4/program.vecDSL").toString());
			child.environment().put("VECDSL_COVERAGE_INDEX_OVERLAY", folder.toString());
			child.redirectErrorStream(true);
			Process process = child.start();
			String printed = new String(process.getInputStream().readAllBytes(), StandardCharsets.UTF_8);
			require(process.waitFor() == 0 && printed.contains("VC002 [Snapshot.scope]"), "VC002 under the synthetic fixture: " + printed);
			ModuleCache.deleteTree(folder);
			try (Connection c = registry.coreConnection("duckdb", null)) {
				PreparedStatement deny = c.prepare(tck("T-PREP-5/program.vecDSL"),
						new Connection.PrepareOptions(Connection.ConcealedPolicy.DENY, false));
				require(deny.diagnostics().stream().anyMatch(d -> d.code().equals("VC006")), "VC006 deny");
				raises("VC006", () -> deny.execute("similar"));
				PreparedStatement warn = c.prepare(tck("T-PREP-5/program.vecDSL"),
						new Connection.PrepareOptions(Connection.ConcealedPolicy.WARN, false));
				raises("VC005", () -> warn.execute("similar"));
				PreparedStatement secret = c.prepare(tck("T-SEC-1/literal.vecDSL"));
				require(secret.diagnostics().stream().filter(d -> d.code().equals("VN002")).count() == 3, "VN002");
			}
		});

		// ---------------------------------------------------------------- prepareIr
		check("prepareIr: the IR of duckdb_demo gives the text's IR hash, statements and parameters", () -> {
			Map<String, Object> ir = Json.parseObject(Files.readString(
					root.resolve("spec/conformance/duckdb_demo/ir.json"), StandardCharsets.UTF_8));
			PreparedImpl fromIr = (PreparedImpl) registry.prepareIr(ir, "duckdb");
			PreparedImpl fromText = (PreparedImpl) registry.prepare(demo, "duckdb");
			require(fromIr.irHash().equals(fromText.irHash()), "IR hash");
			require(fromIr.statements().size() == fromText.statements().size(), "statements");
			for (int i = 0; i < fromIr.statements().size(); i++) {
				StatementInfo a = fromIr.statement(i);
				StatementInfo b = fromText.statement(i);
				require(a.construct().equals(b.construct()) && a.kind() == b.kind()
						&& a.parameters().equals(b.parameters()), "statement " + i);
			}
			require(fromIr.parameters().equals(fromText.parameters()), "parameters");
			require(fromIr.text() != null && !fromIr.text().isEmpty(), "the text printed from the IR");
		});
		check("prepareIr: an IR version outside >=1.0,<2.0 is VV002", () -> {
			raises("VV002", () -> registry.prepareIr(Json.parseObject(tck("T-VER-1/ir-2.0.json")), "duckdb"));
			raises("VV002", () -> registry.prepareIr(Json.parseObject(tck("T-VER-1/ir-0.9.json")), "duckdb"));
		});
		check("prepareIr: an unresolved IR reference is VV001 with the linker's code", () -> {
			Map<String, Object> ir = Json.parseObject(Files.readString(
					root.resolve("spec/conformance/duckdb_demo/ir.json"), StandardCharsets.UTF_8));
			@SuppressWarnings("unchecked")
			Map<String, Object> program = (Map<String, Object>) ir.get("program");
			@SuppressWarnings("unchecked")
			List<Object> methods = (List<Object>) program.get("methods");
			@SuppressWarnings("unchecked")
			Map<String, Object> count = (Map<String, Object>) methods.get(13);
			count.put("collection", "nosuch");
			VdbcException e = raises("VV001", () -> registry.prepareIr(ir, "duckdb"));
			require(Pipeline.LINKING.equals(e.getDiagnostics().get(0).detail()), "detail");
			require(e.getDiagnostics().get(0).message().startsWith("Couldn't resolve reference to"),
					"message " + e.getDiagnostics().get(0).message());
		});

		// ---------------------------------------------------------------- binding and execution at level Core
		check("binding: VB001, VB002 for each type, VB005, defaults, rebinding", () -> {
			try (Connection c = registry.coreConnection("duckdb", null)) {
				StatementImpl p = (StatementImpl) c.prepare(tck("T-BIND-2/program.vecDSL"));
				raises("VB001", () -> p.bind("nope", 1L));
				Map<String, Object> wrong = new LinkedHashMap<>();
				wrong.put("v", "abc");
				wrong.put("sv", List.of(1.0, 2.0));
				wrong.put("mv", List.of(0.1, 0.2));
				wrong.put("q", 42L);
				wrong.put("n", 1.5);
				wrong.put("p", "cheap");
				wrong.put("flag", "yes");
				wrong.put("cats", "books");
				wrong.put("rows", Map.of("id", 1));
				wrong.put("doc", new Object());
				for (Map.Entry<String, Object> w : wrong.entrySet()) {
					VdbcException e = raises("VB002", () -> p.bind(w.getKey(), w.getValue()));
					require(w.getKey().equals(((Errors.BindingError) e).parameter()), "parameter");
				}
				p.bind("v", new float[] {0.9f, 0.1f, 0f, 0.1f});
				p.bind("sv", new SparseVector(new int[] {0, 3}, new float[] {1f, 0.5f}));
				p.bind("mv", new float[][] {{0.1f, 0.2f, 0.3f, 0.4f}});
				p.bind("q", "text");
				p.bind("n", 3L);
				p.bind("p", 60.5);
				p.bind("flag", true);
				p.bind("cats", List.of("a"));
				p.bind("rows", List.of(Map.of("id", 1)));
				p.bind("doc", Map.of("k", List.of(1L, "x")));
				raises("VB005", () -> p.bind("v", new float[] {0.9f, 0.1f}));
				StatementImpl d = (StatementImpl) c.prepare(tck("T-BIND-5/program.vecDSL"));
				require(Long.valueOf(60).equals(d.effectiveBindings("similar").get("maxPrice")), "default");
				d.bind("maxPrice", 30L);
				require(Long.valueOf(30).equals(d.effectiveBindings("similar").get("maxPrice")), "bound");
			}
		});
		check("A null bound to a compared parameter is refused in the pre-flight check with the check's code and message ", () -> {
			String text = String.join("\n", "script nullParameters", "targets [ duckdb ]", "param cat : text = null",
					"param anyCat : json = \"a\"", "param cats : json = [\"a\"]",
					"connectLocal: create connection local uri \"duckdb://:memory:\"",
					"createItems: create collection items { primary id field id type int field cat type varchar vector-field v type float_vector dim 2 } if-not-exists",
					"byCat: vector-search in items top 2 query vector [1.0, 0.0] using v output [id] where cat eq $cat",
					"notCat: vector-search in items top 2 query vector [1.0, 0.0] using v output [id] where cat neq $anyCat",
					"inCats: vector-search in items top 2 query vector [1.0, 0.0] using v output [id] where cat not_in $cats", "");
			try (Connection c = registry.coreConnection("duckdb", name -> null)) {
				PreparedStatement p = c.prepare(text);
				java.util.List<String> withNull = new java.util.ArrayList<>(java.util.Arrays.asList("a", null));
				for (Object[] probe : new Object[][] {{"byCat", null, null}, {"notCat", "anyCat", null}, {"inCats", "cats", withNull}}) {
					if (probe[1] != null) {
						p.bind((String) probe[1], probe[2]);
					}
					VdbcException e = raises("VV000", () -> p.execute((String) probe[0]));
					require("wf.cmp.nullLiteral".equals(e.getDiagnostics().get(0).detail()), "detail");
					require("comparison with null is constant; use is_null or is_not_null".equals(e.getMessage()), "message: " + e.getMessage());
					require(probe[0].equals(e.getDiagnostics().get(0).statementLabel()), "statement");
				}
				p.bind("cat", "a");
				p.bind("anyCat", "b");
				p.bind("cats", List.of("a", "b"));
				for (String label : List.of("byCat", "notCat", "inCats")) {
					raises("VC005", () -> p.execute(label));
				}
			}
		});
		check("execute at level Core: pre-flight first (VB003, VB004, VC001), then VC005; VC007; VS000", () -> {
			try (Connection c = registry.coreConnection("duckdb", name -> null)) {
				PreparedStatement p = c.prepare(tck("T-BIND-3/program.vecDSL"));
				VdbcException e = raises("VB003", () -> p.execute("similar"));
				require("similar".equals(e.getDiagnostics().get(0).statementLabel()), "statement");
				raises("VC005", () -> p.execute("createProducts"));
				raises("VC007", () -> c.prepare(demo)
						.execute(new PreparedStatement.ExecuteOptions(PreparedStatement.OnError.CONTINUE)));
				raises("VC007", c::rollback);
				c.commit();
				raises("VC007", () -> c.prepare(demo, new Connection.PrepareOptions(Connection.ConcealedPolicy.ALLOW,
						true)));
				PreparedStatement env = c.prepare("script e\ncreateItems: create collection items { primary id field id "
						+ "type int field note type varchar vector-field embedding type float_vector dim 2 metric cosine } "
						+ "if-not-exists\nseed: insert into items values [ { id: 1, note: env(\"VDBC_UNSET_7\"), "
						+ "embedding: [1.0, 0.0] } ]\n");
				raises("VB004", env::execute);
				p.close();
				raises("VS000", p::statements);
			}
			Connection closed = registry.coreConnection("duckdb", null);
			closed.close();
			closed.close();
			require(closed.isClosed() && !closed.isValid(0), "closed");
			raises("VS000", () -> closed.prepare(demo));
			raises("VS000", closed::target);
		});

		// ---------------------------------------------------------------- capabilities
		check("capabilities: coverage summary of the index, status(), rows(), versions().host", () -> {
			Capabilities caps = registry.capabilities("qdrant");
			var summary = caps.coverage();
			int sum = summary.pending();
			for (int n : summary.byStatus().values()) {
				sum += n;
			}
			require(summary.rows() == 456 && sum == 456, "rows " + summary.rows() + " sum " + sum);
			require(summary.vendor().equals("qdrant") && summary.source().endsWith("COVERAGE.md"), "identity");
			Optional<CoverageRow> row = caps.status("Method Transaction");
			require(row.isPresent() && row.get().status() == CoverageRow.Status.UNSUPPORTED, "Transaction on qdrant");
			require(caps.status("Method Nothing").isEmpty(), "unknown row");
			require(caps.rows("pending", null).stream().allMatch(r -> r.pending() != CoverageRow.Pending.NONE),
					"pending rows");
			require(caps.rows("native", "Method ").stream().allMatch(r -> r.status() == CoverageRow.Status.NATIVE
					&& r.construct().startsWith("Method ")), "native Method rows");
			require(caps.versions().host().equals(System.getProperty("java.version")), "host");
			require(caps.versions().vecdslRange().equals(">=1.0,<2.0"), "range");
			raises("VC005", () -> registry.capabilities("novendor"));
			Capabilities.ProgramReport bad = registry.capabilities("duckdb").check("script broken\nx: drop\n");
			require(!bad.runnable() && bad.statements().isEmpty(), "check of a broken program");
		});

		// ---------------------------------------------------------------- the toolchain bridge
		check("toolchain: one injector per JVM; prepares are served one at a time across threads", () -> {
			int starts = ToolchainBridge.BRIDGE.starts();
			List<Thread> threads = new ArrayList<>();
			AtomicReference<Throwable> failure = new AtomicReference<>();
			CountDownLatch go = new CountDownLatch(1);
			int before = ToolchainBridge.BRIDGE.served().size();
			for (String target : List.of("duckdb", "qdrant", "milvus", "redis")) {
				Thread t = new Thread(() -> {
					try {
						go.await();
						registry.prepare(Adapterless.withTargets(demo, target.equals("duckdb") ? null : target), target);
					} catch (Throwable e) {
						failure.set(e);
					}
				});
				threads.add(t);
				t.start();
			}
			go.countDown();
			for (Thread t : threads) {
				t.join();
			}
			require(failure.get() == null, "a concurrent prepare failed: " + failure.get());
			require(ToolchainBridge.BRIDGE.starts() == starts, "a second injector");
			List<ToolchainBridge.Served> served = ToolchainBridge.BRIDGE.served();
			served = served.subList(before, served.size());
			require(served.size() >= 4, "served " + served.size());
			for (int i = 1; i < served.size(); i++) {
				require(served.get(i).beginNanos() >= served.get(i - 1).endNanos(), "two requests overlapped");
			}
		});
		check("toolchain: each program in a resource set of its own (no declaration leaks to the next prepare)", () -> {
			String declares = "script a\ncreateItems: create collection items { primary id field id type int "
					+ "vector-field embedding type float_vector dim 2 metric cosine } if-not-exists\n"
					+ "n: count in items\n";
			String refers = "script b\nn: count in items\n";
			require(registry.prepare(declares, "duckdb").statements().size() == 2, "the declaring program");
			raises("VV001", () -> registry.prepare(refers, "duckdb"));
			require(registry.prepare(declares, "duckdb").statements().size() == 2, "the declaring program again");
		});
		check("toolchain: a failing call is VI000; a failing generation is a VI000 warning and execute refuses", () -> {
			Function<String, String> real = realServer();
			try {
				ToolchainBridge.BRIDGE.replaceForTests(() -> line -> line.contains("\"method\":\"prepare\"")
						? "{\"jsonrpc\":\"2.0\",\"id\":1,\"error\":{\"code\":-32000,\"message\":\"Toolchain failure: "
								+ "injected\"}}"
						: real.apply(line));
				VdbcException e = raises("VI000", () -> registry.prepare(demo + "\n", "duckdb"));
				require(e instanceof VdbcException.Internal, "class " + e.getClass());
				ToolchainBridge.BRIDGE.replaceForTests(() -> line -> line.contains("\"generate\":true")
						? "{\"jsonrpc\":\"2.0\",\"id\":1,\"error\":{\"code\":-32000,\"message\":\"Toolchain failure: "
								+ "generation injected\"}}"
						: real.apply(line));
				try (Connection c = registry.coreConnection("duckdb", null)) {
					PreparedStatement p = c.prepare(demo.replace("productCatalog", "productCatalogTwo"));
					Diagnostic d = p.diagnostics().stream().filter(x -> x.code().equals("VI000")).findFirst()
							.orElseThrow();
					require(d.severity() == Diagnostic.Severity.WARNING
							&& "vecdsl.toolchain.generation".equals(d.detail()), "warning " + d);
					require(!p.report().runnable(), "runnable");
					raises("VI000", () -> p.execute("createProducts"));
				}
				ToolchainBridge.BRIDGE.replaceForTests(() -> {
					throw new NoClassDefFoundError("org/ftn/vecDSL/cli/Server");
				});
				e = raises("VI000", () -> registry.prepare(demo, "duckdb"));
				require("vecdsl.toolchain.not-found".equals(e.getDiagnostics().get(0).detail()), "detail "
						+ e.getDiagnostics().get(0).detail());
			} finally {
				ToolchainBridge.BRIDGE.replaceForTests(() -> real);
			}
			require(registry.prepare(demo, "duckdb").statements().size() == 14, "the toolchain works again");
		});
		check("toolchain: a coverage index or language outside the core's is refused (D20, D21)", () -> {
			Map<String, Object> answer = new LinkedHashMap<>(ToolchainBridge.BRIDGE.initialize());
			Core.validateToolchain(answer);
			Map<String, Object> other = Json.copy(answer);
			@SuppressWarnings("unchecked")
			Map<String, Object> first = (Map<String, Object>) ((List<Object>) other.get("targets")).get(0);
			first.put("coverageSha256", "0".repeat(64));
			try {
				Core.validateToolchain(other);
				throw new AssertionError("accepted another coverage index");
			} catch (ToolchainBridge.Failure f) {
				require("vecdsl.toolchain.coverage".equals(f.detail()), "detail " + f.detail());
			}
			Map<String, Object> language = Json.copy(answer);
			language.put("language", "2.0");
			try {
				Core.validateToolchain(language);
				throw new AssertionError("accepted vecDSL 2.0");
			} catch (ToolchainBridge.Failure f) {
				require("vecdsl.toolchain.version".equals(f.detail()), "detail " + f.detail());
			}
		});
		check("module cache: a text that differs only in layout hits the cache (same IR hash, no generator)", () -> {
			PreparedImpl a = (PreparedImpl) registry.prepare(demo, "duckdb");
			int before = ToolchainBridge.BRIDGE.served().size();
			PreparedImpl b = (PreparedImpl) registry.prepare(demo.replace("\n", "\n\n"), "duckdb");
			List<ToolchainBridge.Served> served = ToolchainBridge.BRIDGE.served();
			require(a.irHash().equals(b.irHash()), "IR hash");
			require("hit".equals(b.cache()), "cache " + b.cache());
			require(served.size() - before == 1, "requests " + (served.size() - before) + " (prepare only)");
			require(b.moduleFolder().startsWith(cache), "folder " + b.moduleFolder());
			require(Files.isRegularFile(b.moduleFolder().resolve(ModuleCache.MANIFEST)), "manifest");
		});

		// ---------------------------------------------------------------- events and the recorder
		check("events: prepare.start, prepare.end (cache), execute.start, error, connection.close; recorder lines", () -> {
			List<Listener.Event> events = new ArrayList<>();
			Listener plain = new Listener() {
				@Override
				public boolean includeProgramText() {
					return false;
				}

				@Override
				public void onEvent(Event event) {
					events.add(event);
				}
			};
			Path file = Files.createTempFile("vdbc-recorder-", ".jsonl");
			Connection c = registry.coreConnection("duckdb", null);
			c.addListener(plain);
			c.addListener(new Events.JsonLinesRecorder(file));
			try {
				c.prepare(demo).execute("createProducts");
			} catch (VdbcException e) {
				require(e.getCode().equals("VC005"), "VC005");
			}
			c.close();
			List<String> names = events.stream().map(Listener.Event::name).toList();
			require(names.equals(List.of("prepare.start", "prepare.end", "execute.start", "error",
					"connection.close")), "events " + names);
			require(events.stream().allMatch(e -> e.programText() == null), "program text without consent");
			List<String> lines = Files.readAllLines(file, StandardCharsets.UTF_8);
			require(lines.size() == 5, "recorded lines " + lines.size());
			long seq = 0;
			for (String line : lines) {
				Map<String, Object> value = Json.parseObject(line);
				require(Long.valueOf(1).equals(value.get("v")) && Events.SESSION.equals(value.get("session")),
						"v and session");
				require(Long.valueOf(++seq).equals(value.get("seq")), "seq");
			}
			require(Json.parseObject(lines.get(1)).containsKey("cache"), "prepare.end has cache");
			Files.deleteIfExists(file);
		});

		// ---------------------------------------------------------------- D40
		d40();

		// ---------------------------------------------------------------- the SPI end to end (fake driver)
		String gson = System.getProperty("vecdsl.gson", "");
		if (gson.isEmpty()) {
			skip("SPI end to end with a fake driver (compile, load, plan, bind, execute, result kinds)",
					"Gson 2.13.2 is not on the class path (GSON_JAR or ~/.m2): the generated Java runtime imports it, so "
							+ "the generated module cannot be compiled");
		} else {
			endToEnd(demo);
		}
	}

	/**
	 * D40: Spi.kindOf gives a driver the kind of each child of a BATCH plan, no driver of the
	 * repository keeps a copy of the table of SPEC 6.5, the core refuses a driver whose declared VDBC version or vecDSL
	 * range is not its own, and every driver's pom takes the core as a range (SPEC 5, item 10).
	 */
	private void d40() {
		check("D40: Spi.kindOf answers the table of SPEC 6.5 (SKIPPED for a connection, DONE for an unknown construct)",
				() -> {
					for (Map.Entry<String, StatementResult.Kind> entry : Ir.KIND_OF.entrySet()) {
						require(org.ftn.vecdsl.vdbc.spi.Spi.kindOf(Map.of("$type", entry.getKey())) == entry.getValue(),
								entry.getKey());
					}
					require(org.ftn.vecdsl.vdbc.spi.Spi.kindOf(Map.of("$type", "Create", "definition",
							Map.of("$type", "Connection"))) == StatementResult.Kind.SKIPPED, "connection");
					require(org.ftn.vecdsl.vdbc.spi.Spi.kindOf(Map.of("$type", "NoSuchConstruct"))
							== StatementResult.Kind.DONE, "unknown construct");
				});
		check("D40: Spi.kindOf of the children of a BatchQuery and a Transaction equals the core's child kinds", () -> {
			Map<String, Object> batch = Map.of("$type", "BatchQuery", "queries", List.of(Map.of("$type", "VectorSearch"),
					Map.of("$type", "Count"), Map.of("$type", "GetById")));
			Map<String, Object> transaction = Map.of("$type", "Transaction", "methods",
					List.of(Map.of("$type", "Insert"), Map.of("$type", "Scroll")));
			for (Map<String, Object> node : List.of(batch, transaction)) {
				List<StatementResult.Kind> kinds = new ArrayList<>();
				for (Object child : Ir.list(node.getOrDefault("queries", node.get("methods")))) {
					kinds.add(org.ftn.vecdsl.vdbc.spi.Spi.kindOf(Ir.map(child)));
				}
				require(kinds.equals(Results.childKinds(node)), "kinds " + kinds);
			}
		});
		check("D40: a driver of another VDBC version, or of a vecDSL range outside the core's, is refused (VI000)", () -> {
			for (String[] declared : new String[][] { { "0.2", ">=1.0,<2.0" }, { null, ">=1.0,<2.0" },
					{ "0.1", ">=2.0,<3.0" } }) {
				Declaring fake = new Declaring(declared[0], declared[1]);
				CoreRegistry.register(fake);
				try {
					VdbcException e = raises("VI000", () -> registry.connect("vecdsl:pinecone:x", Map.of(), null));
					require(fake.opened == 0, "a refused driver was opened: " + e.getMessage());
				} finally {
					CoreRegistry.unregister(fake);
				}
			}
		});
		check("D40: a driver that declares the core's VDBC version and vecDSL range opens", () -> {
			Declaring fake = new Declaring(Core.VDBC_VERSION, Core.VECDSL_RANGE);
			CoreRegistry.register(fake);
			try (Connection c = registry.connect("vecdsl:pinecone:x", Map.of(), null)) {
				require(fake.opened == 1 && c.target().equals("pinecone"), "opened " + fake.opened);
			} finally {
				CoreRegistry.unregister(fake);
			}
		});
		check("D40: no Java driver keeps a table of SPEC 6.5; every driver pom takes the core as a range", () -> {
			Path drivers = root.resolve("vdbc-java/drivers");
			List<String> offenders = new ArrayList<>();
			if (Files.isDirectory(drivers)) {
				try (var poms = Files.list(drivers)) {
					for (Path folder : poms.filter(f -> Files.isRegularFile(f.resolve("pom.xml"))).sorted().toList()) {
						String pom = Files.readString(folder.resolve("pom.xml"), StandardCharsets.UTF_8);
						if (!pom.matches("(?s).*<artifactId>vecdsl-driver</artifactId>\\s*<version>\\[[^<]*\\)</version>.*")) {
							offenders.add(folder.getFileName() + "/pom.xml");
						}
						Path main = folder.resolve("src/main/java");
						if (Files.isDirectory(main)) {
							try (var files = Files.walk(main)) {
								for (Path file : files.filter(f -> f.toString().endsWith(".java")).toList()) {
									if (Files.readString(file, StandardCharsets.UTF_8).contains(
											"static StatementResult.Kind kindOf(")) {
										offenders.add(drivers.relativize(file).toString());
									}
								}
							}
						}
					}
				}
			}
			require(offenders.isEmpty(), "offenders " + offenders);
		});
	}

	private void endToEnd(String demo) {
		FakeDuckdb fake = new FakeDuckdb();
		CoreRegistry.register(fake);
		try {
			check("SPI: a registered driver is found; descriptor, features, conformance; level Execute connection", () -> {
				require(registry.drivers().size() == 1 && registry.driver("duckdb").vendor().equals("duckdb"),
						"drivers");
				try (Connection c = registry.connect("vecdsl:duckdb::memory:", Map.of(), null)) {
					require(c.capabilities().features().isPresent(), "features");
					require(c.unwrap(String.class).equals("fake-duckdb-client"), "unwrap");
					raises("VC007", () -> c.prepare(demo).cancel());
				}
			});
			check("SPI end to end: the generated module compiles and loads, plans are MethodHandles, every kind", () -> {
				FakeDuckdb.PLANS.clear();
				FakeDuckdb.SQL.clear();
				try (Connection c = registry.connect("vecdsl:duckdb::memory:", Map.of(), null)) {
					StatementImpl p = (StatementImpl) c.prepare(demo);
					require(p.plans() != null && p.plans().size() == 14, "plans " + p.plans());
					require(p.diagnostics().stream().noneMatch(d -> d.code().equals("VI000")), "VI000 "
							+ p.diagnostics());
					p.bind("queryVector", new float[] {0.9f, 0.1f, 0f, 0.1f});
					ExecutionResult result = p.execute();
					require(result.results().size() == 14, "results " + result.results().size());
					require(result.get("connectLocal").kind() == StatementResult.Kind.SKIPPED
							&& result.get("connectLocal").skippedReason().startsWith("connection statements"),
							"skipped");
					StatementResult similar = result.get("similar");
					List<Hit> hits = similar.rows().fetchAll();
					require(hits.size() == 2 && Long.valueOf(1).equals(hits.get(0).key())
							&& hits.get(0).score() == 0.98 && "id".equals(hits.get(0).keyField())
							&& "one".equals(hits.get(0).fields().get("title")), "hits " + hits);
					require(similar.rows().scoreInfo().metric().equals("cosine"), "scoreInfo");
					require(result.get("seed").count() == 1 && result.get("seed").counts().containsKey("insert_count"),
							"count " + result.get("seed").counts());
					require(result.get("seed").generatedKeys().isEmpty(), "no generated keys without auto-id");
					RawResult.Counts keyed = Spi.counts(Map.of("insert_count", 2, "generated_keys", List.of(7, "k")));
					require(keyed.counts().equals(Map.of("insert_count", 2L)) && keyed.generatedKeys().equals(List.of(7L, "k")),
							"generated keys beside the counts: " + keyed);
					require(Long.valueOf(3).equals(result.get("cheapBooks").value()), "value "
							+ result.get("cheapBooks").value());
					require(result.get("dropOld").applied().isEmpty(), "applied");
					raises("VS001", () -> result.get("seed").rows());
					require(!FakeDuckdb.PLANS.contains("connectLocal"), "a plan for a connection statement");
					require(FakeDuckdb.SQL.stream().anyMatch(s -> s.contains("array_cosine_distance")),
							"the generated SQL reached the fake connection");
					StatementResult one = p.execute("keywords");
					require(one.kind() == StatementResult.Kind.ROWS, "one statement");
				}
			});
			check("SPI: a json parameter reaches the generated method as it is bound", () -> {
				FakeDuckdb.SQL.clear();
				try (Connection c = registry.connect("vecdsl:duckdb::memory:", Map.of(), null)) {
					StatementImpl p = (StatementImpl) c.prepare("script j\nparam doc : json\nparam key : int\n"
							+ "make: create collection items { primary id field id type int field meta type json "
							+ "vector-field v type float_vector dim 2 metric cosine }\n"
							+ "put: insert into items values [ { id: $key, meta: $doc, v: [1.0, 0.0] } ]\n");
					require(p.plans() != null && p.plans().size() == 2 && p.diagnostics().stream().noneMatch(d -> d.code().equals("VI000")),
							"plans " + p.diagnostics());
					p.bind("key", 1).bind("doc", Map.of("n", 1152921504606846977L));
					require(p.execute("put").count() == 1, "count");
				}
			});
			check("SPI: a refused statement gives no plan to the driver; VC001 at execution, before any call", () -> {
				FakeDuckdb.PLANS.clear();
				try (Connection c = registry.connect("vecdsl:duckdb::memory:", Map.of(), null)) {
					PreparedStatement p = c.prepare(tck("T-PREP-5/program.vecDSL"),
							new Connection.PrepareOptions(Connection.ConcealedPolicy.DENY, false));
					raises("VC006", p::execute);
					require(FakeDuckdb.PLANS.isEmpty(), "plans " + FakeDuckdb.PLANS);
				}
			});
			check("SPI: a vendor error stops the execution with Execution; completed results and the cause kept", () -> {
				try (Connection c = registry.connect("vecdsl:duckdb::memory:", Map.of(), null)) {
					PreparedStatement p = c.prepare(demo);
					FakeDuckdb.FAIL_AT = "similar";
					try {
						p.execute();
						throw new AssertionError("the execution did not stop");
					} catch (VdbcException.Execution e) {
						require(e.getCode().equals("VE000") && e.getFailedLabel().equals("similar"), "failure " + e);
						require(e.getCompleted().size() == 4 && e.getFailedIndex() == 4, "completed "
								+ e.getCompleted().size());
						VdbcException cause = (VdbcException) e.getCause();
						Diagnostic d = cause.getDiagnostics().get(0);
						require(d.vendor() != null && d.vendor().message().equals("boom")
								&& d.vendor().exceptionType().equals(IllegalStateException.class.getName()), "vendor "
										+ d.vendor());
						require(cause.getCause() instanceof IllegalStateException, "the vendor exception is the cause");
					} finally {
						FakeDuckdb.FAIL_AT = null;
					}
				}
			});
		} finally {
			CoreRegistry.unregister(fake);
		}
	}

	private static Function<String, String> realServer() {
		org.ftn.vecDSL.cli.Server server = new org.ftn.vecDSL.cli.Server(new org.ftn.vecDSL.cli.Toolchain(),
				new java.io.PrintStream(java.io.OutputStream.nullOutputStream()));
		return server::handle;
	}

	/** The targets-line rewrite of the TCK, for the tests. */
	static final class Adapterless {
		private Adapterless() {
		}

		static String withTargets(String text, String target) {
			String clause = target == null ? "" : "targets [ " + target + " ]";
			StringBuilder out = new StringBuilder();
			boolean done = false;
			for (String line : text.split("\n", -1)) {
				if (!done && line.strip().matches("^targets\\s*\\[[^\\]]*\\]\\s*$")) {
					out.append(clause);
					done = true;
				} else {
					out.append(line);
				}
				out.append('\n');
			}
			String result = out.substring(0, out.length() - 1);
			if (!done && target != null) {
				result = result.replaceFirst("(?m)^(script \\S+)", "$1 " + clause);
			}
			return result;
		}
	}

	/**
	 * A float parameter, and the values of the float fields of a records parameter
	 * written into a collection the program defines, are bound as the nearest binary32 value (a cast to float), on the
	 * shared vectors of org.ftn.vecDSL/.../generator/common/shapes/numbers.json, which the Python and TypeScript cores test as well.
	 */
	@SuppressWarnings("unchecked")
	private void binary32(Path root) {
		ParameterInfo single = new ParameterInfo("p", ParameterInfo.ParamType.FLOAT, false, null);
		check("binary32: float parameters are binary32 on the shared vectors", () -> {
			Map<String, Object> numbers = (Map<String, Object>) Json.parse(Files.readString(
					root.resolve("org.ftn.vecDSL/src/org/ftn/vecDSL/generator/common/shapes/numbers.json"), StandardCharsets.UTF_8));
			for (Object item : (List<Object>) numbers.get("binary32")) {
				List<Object> pair = (List<Object>) item;
				if (pair.get(1) == null) {
					raises("VB002", () -> StatementImpl.binary32Value(single, pair.get(0), List.of(), "p"));
				} else {
					Object bound = StatementImpl.binary32Value(single, pair.get(0), List.of(), "p");
					require(((Number) bound).doubleValue() == ((Number) pair.get(1)).doubleValue(), pair + " gave " + bound);
				}
			}
		});
		check("binary32: an exact integer stays as bound, other types are untouched", () -> {
			require(Long.valueOf(60).equals(StatementImpl.binary32Value(single, 60L, List.of(), "p")), "60");
			require(Double.valueOf(16777216).equals(StatementImpl.binary32Value(single, 16777217L, List.of(), "p")), "2^24 + 1");
			ParameterInfo vector = new ParameterInfo("q", ParameterInfo.ParamType.VECTOR, false, null);
			require(List.of(0.1).equals(StatementImpl.binary32Value(vector, List.of(0.1), List.of(), "q")), "vector");
		});
		check("binary32: records round only the float fields of the collection they are written into", () -> {
			Map<String, Object> program = (Map<String, Object>) Json.parse("""
					{"methods": [
					 {"$type": "Create", "definition": {"$type": "VectorCollection", "name": "k", "fields": [
					  {"$type": "PayloadField", "name": "id", "type": "bigint"}, {"$type": "PayloadField", "name": "f0", "type": "float"},
					  {"$type": "PayloadField", "name": "d0", "type": "double"},
					  {"$type": "PayloadField", "name": "a0", "type": "array", "elementType": "float"},
					  {"$type": "VectorField", "name": "v0", "type": "float_vector", "dimension": 2}]}},
					 {"$type": "Insert", "collection": "k", "source": {"$type": "ParamSource", "param": {"$type": "ParamRef", "param": "r0"}}},
					 {"$type": "Upsert", "collection": "elsewhere", "source": {"$type": "ParamSource", "param": {"$type": "ParamRef", "param": "r1"}}}]}
					""");
			Map<String, List<String>> fields = Ir.binary32Fields(program);
			require(fields.equals(Map.of("r0", List.of("f0", "a0"))), "fields " + fields);
			ParameterInfo records = new ParameterInfo("r0", ParameterInfo.ParamType.RECORDS, false, null);
			Map<String, Object> record = new LinkedHashMap<>();
			record.put("id", 26L);
			record.put("f0", -35.781);
			record.put("d0", -35.781);
			record.put("a0", java.util.Arrays.asList(0.1, null));
			record.put("v0", List.of(0.1, 0.2));
			List<Object> bound = (List<Object>) StatementImpl.binary32Value(records, List.of(record), fields.get("r0"), "r0");
			Map<String, Object> first = (Map<String, Object>) bound.get(0);
			require(first.get("f0").equals(-35.78099822998047) && first.get("d0").equals(-35.781)
					&& first.get("a0").equals(java.util.Arrays.asList(0.10000000149011612, null))
					&& first.get("v0").equals(List.of(0.1, 0.2)) && record.get("f0").equals(-35.781), "bound " + first);
		});
	}

	public static void main(String[] args) throws Exception {
		if (args.length == 2 && args[0].equals("--pending-fixture")) { // The child JVM of the VC002 case
			PreparedProgram p = CoreRegistry.instance().prepare(Files.readString(Path.of(args[1]), StandardCharsets.UTF_8), "qdrant");
			System.out.println("VC002 " + p.diagnostics().stream().filter(d -> d.code().equals("VC002")).map(Diagnostic::construct).toList());
			System.exit(0);
		}
		Path root = Path.of(System.getProperty("vecdsl.root", "../.."));
		Path cache = Files.createTempDirectory("vdbc-java-tests-cache-");
		CoreTests tests = new CoreTests(root.toAbsolutePath().normalize());
		long started = System.nanoTime();
		try {
			tests.run(cache);
		} finally {
			ModuleCache.deleteTree(cache);
		}
		System.out.println("unit tests (java core): " + tests.passed + " passed, " + tests.failed + " failed, "
				+ tests.skipped + " skipped (" + (System.nanoTime() - started) / 1_000_000 + " ms)");
		System.exit(tests.failed > 0 ? 1 : 0);
	}
}
