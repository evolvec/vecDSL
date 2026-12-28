/*
 * vecdsl-driver-qdrant for Java. Apache-2.0.
 */
package org.ftn.vecdsl.vdbc.driver.qdrant;

import java.io.ByteArrayInputStream;
import java.io.IOException;
import java.io.InputStream;
import java.io.OutputStream;
import java.io.UncheckedIOException;
import java.net.InetSocketAddress;
import java.util.Base64;
import java.util.LinkedHashMap;
import java.util.concurrent.ConcurrentHashMap;
import java.util.concurrent.CopyOnWriteArrayList;

import javax.crypto.Mac;
import javax.crypto.spec.SecretKeySpec;

import com.google.gson.Gson;
import com.google.gson.GsonBuilder;
import com.google.gson.ToNumberPolicy;
import com.sun.net.httpserver.HttpExchange;
import com.sun.net.httpserver.HttpServer;

import io.grpc.HandlerRegistry;
import io.grpc.Metadata;
import io.grpc.MethodDescriptor;
import io.grpc.Server;
import io.grpc.ServerCall;
import io.grpc.ServerMethodDefinition;
import io.grpc.netty.shaded.io.grpc.netty.NettyServerBuilder;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.ArrayList;
import java.util.List;
import java.util.Map;
import java.util.Random;
import java.util.regex.Matcher;
import java.util.regex.Pattern;

import io.grpc.Status;
import io.grpc.StatusRuntimeException;
import io.qdrant.client.QdrantClient;
import io.qdrant.client.QdrantGrpcClient;

import org.ftn.vecdsl.vdbc.Capabilities;
import org.ftn.vecdsl.vdbc.Connection;
import org.ftn.vecdsl.vdbc.Diagnostic;
import org.ftn.vecdsl.vdbc.Driver;
import org.ftn.vecdsl.vdbc.ExecutionResult;
import org.ftn.vecdsl.vdbc.Hit;
import org.ftn.vecdsl.vdbc.PreparedStatement;
import org.ftn.vecdsl.vdbc.Registry;
import org.ftn.vecdsl.vdbc.StatementResult;
import org.ftn.vecdsl.vdbc.VdbcException;
import org.ftn.vecdsl.vdbc.core.Json;
import org.ftn.vecdsl.vdbc.spi.RawResult;
import org.ftn.vecdsl.vdbc.spi.StatementPlan;
import org.ftn.vecdsl.vdbc.spi.VendorFailure;
import org.ftn.vecdsl.vdbc.driver.qdrant.runtime.QdrantRuntime;

/**
 * The unit tests of the Java Qdrant driver, a main-class runner (no test framework: the build is javac alone), in
 * the style of the other driver tests. One line per case and a summary; exit status 1 when a case failed. The cases
 * that need a server read its REST URL from VECDSL_TEST_QDRANT_URL (http://localhost:6333, gRPC on 6334 or
 * VECDSL_TEST_QDRANT_GRPC_PORT, the key in VECDSL_QDRANT_API_KEY), as the Python driver's tests do, and are skipped
 * without it.
 */
public final class QdrantDriverTests {

	private int passed;
	private int failed;
	private int skipped;
	private final Path root = Path.of("").toAbsolutePath();
	private final Registry registry = Registry.get();
	private final QdrantDriver driver = new QdrantDriver();
	private final String server = System.getenv("VECDSL_TEST_QDRANT_URL");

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

	private void serverCheck(String name, Body body) {
		if (server == null || server.isEmpty()) {
			skipped++;
			System.out.println("skip " + name + ": needs a server (VECDSL_TEST_QDRANT_URL)");
			return;
		}
		// the server is shared (the TCK runs against it next): drop the collections and aliases the case created, as
		// tcklib/servers.py does
		try (QdrantClient admin = admin()) {
			List<String> collections = admin.listCollectionsAsync().get();
			List<String> aliases = new ArrayList<>();
			admin.listAliasesAsync().get().forEach(a -> aliases.add(a.getAliasName()));
			check(name, body);
			for (var alias : admin.listAliasesAsync().get()) {
				if (!aliases.contains(alias.getAliasName())) {
					admin.deleteAliasAsync(alias.getAliasName()).get();
				}
			}
			for (String collection : admin.listCollectionsAsync().get()) {
				if (!collections.contains(collection)) {
					admin.deleteCollectionAsync(collection).get();
				}
			}
		} catch (Exception e) {
			failed++;
			System.out.println("FAIL " + name + ": the server's inventory or cleanup failed: " + e);
		}
	}

	/** A client of the test server for the cleanup: gRPC on the URL's host, the test's gRPC port, the default key. */
	QdrantClient admin() {
		java.net.URI uri = java.net.URI.create(server);
		String grpc = System.getenv("VECDSL_TEST_QDRANT_GRPC_PORT");
		QdrantGrpcClient.Builder builder = QdrantGrpcClient.newBuilder(uri.getHost(),
				grpc == null || grpc.isEmpty() ? QdrantDriver.DEFAULT_GRPC_PORT : Integer.parseInt(grpc),
				"https".equals(uri.getScheme()));
		String key = System.getenv(QdrantDriver.DEFAULT_API_KEY_ENV);
		if (key != null && !key.isEmpty()) {
			builder.withApiKey(key);
		}
		return new QdrantClient(builder.build());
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
			return e;
		}
		throw new AssertionError("nothing raised, expected " + code);
	}

	String sample(String name) throws Exception {
		return Files.readString(root.resolve("spec/conformance/" + name + "/program.vecDSL"), StandardCharsets.UTF_8);
	}

	String url() {
		return "vecdsl:qdrant:" + server;
	}

	Map<String, Object> serverOptions() {
		String grpc = System.getenv("VECDSL_TEST_QDRANT_GRPC_PORT");
		return grpc == null || grpc.isEmpty() ? Map.of() : Map.of("grpcPort", Integer.parseInt(grpc));
	}

	static StatusRuntimeException grpc(Status.Code code, String description) {
		return Status.fromCode(code).withDescription(description).asRuntimeException();
	}

	@SuppressWarnings("unchecked")
	void run() throws Exception {
		check("descriptor and features: VDBC 0.1, the pinned SDK, no cancel, the core's timeout, no native score", () -> {
			var d = driver.descriptor();
			require(d.vendor().equals("qdrant") && d.driverVersion().equals("0.1.0") && d.vdbcVersion().equals("0.1")
					&& d.vecdslRange().equals(">=1.0,<2.0") && d.conformance() == Driver.Conformance.EXECUTE, "descriptor " + d);
			require(d.sdk().packageName().equals("io.qdrant:client") && "1.20.0".equals(d.sdk().installed())
					&& d.sdk().supported().equals("[1.20.0]"), "sdk " + d.sdk());
			Capabilities.DriverFeatures f = driver.features();
			require(!f.cancel() && f.timeout() == Capabilities.TimeoutEnforcement.CORE && !f.nativeScore() && !f.streaming()
					&& f.transactions() == Capabilities.Transactions.NONE && f.async() == Capabilities.AsyncStyle.NONE
					&& !f.windowedTotals() && f.sessionSettings().isEmpty(), "features " + f);
			require(registry.drivers().stream().anyMatch(x -> x.vendor().equals("qdrant")), "ServiceLoader finds the driver");
		});
		check("the shipped runtime is the generator's (package line aside) and the range is the generated pom's pin", () -> {
			String template = Files.readString(root.resolve(
					"org.ftn.vecDSL/src/org/ftn/vecDSL/generator/qdrant/java/QdrantRuntime.java.template"), StandardCharsets.UTF_8);
			String shipped;
			try (var in = QdrantDriver.class.getClassLoader().getResourceAsStream("META-INF/vecdsl/runtime/QdrantRuntime.java")) {
				require(in != null, "the jar carries META-INF/vecdsl/runtime/QdrantRuntime.java");
				shipped = new String(in.readAllBytes(), StandardCharsets.UTF_8);
			}
			String properties = Files.readString(root.resolve("org.ftn.vecDSL/src/org/ftn/vecDSL/generator/qdrant/qdrant.properties"));
			// the Qdrant template has four more placeholders than the package line, all of them constants of
			// qdrant.properties (the SDK coordinates, the snapshots path): the runtime is the same for every program
			Map<String, String> values = new java.util.HashMap<>();
			Matcher entry = Pattern.compile("(?m)^([\\w.]+)\\s*=\\s*(.*?)\\s*$").matcher(properties);
			while (entry.find()) {
				values.put(entry.group(1), entry.group(2));
			}
			values.put("java.package", "org.ftn.vecdsl.vdbc.driver.qdrant.runtime");
			Matcher placeholder = Pattern.compile("\\{\\{([\\w.]+)\\}\\}").matcher(template);
			StringBuilder rendered = new StringBuilder();
			while (placeholder.find()) {
				placeholder.appendReplacement(rendered, Matcher.quoteReplacement(values.get(placeholder.group(1))));
			}
			placeholder.appendTail(rendered);
			require(shipped.equals(rendered.toString()), "the shipped runtime differs from the rendered template");
			Matcher pin = Pattern.compile("(?m)^sdk\\.java\\.version=(\\S+)").matcher(properties);
			require(pin.find() && QdrantDriver.SUPPORTED.equals("[" + pin.group(1) + "]"), "pin " + QdrantDriver.SUPPORTED);
			require(Versions.inRange("1.20.0", "[1.20.0]") && !Versions.inRange("1.19.0", "[1.20.0]"), "version ranges");
		});
		check("URLs: the local mode is VC007 with the server form; VN000 for an unknown option or a bad grpcPort; VN002 for "
				+ "a secret", () -> {
			require(driver.accepts("vecdsl:qdrant:http://localhost:6333") && driver.accepts("vecdsl:qdrant:https://q.example")
					&& driver.accepts("vecdsl:qdrant::memory:") && driver.accepts("vecdsl:qdrant:local:/tmp/q")
					&& !driver.accepts("vecdsl:qdrant:local:") && !driver.accepts("vecdsl:qdrant:grpc://h"), "accepts");
			for (String local : List.of("vecdsl:qdrant::memory:", "vecdsl:qdrant:local:/tmp/q")) {
				VdbcException e = raises("VC007", () -> registry.connect(local));
				require(e.getMessage().equals(QdrantDriver.NO_LOCAL_MODE) && !e.isTransient(), "message " + e.getMessage());
			}
			raises("VN000", () -> registry.connect("vecdsl:qdrant:http://127.0.0.1:9", Map.of("unknownOption", 1),
					System::getenv));
			raises("VN000", () -> registry.connect("vecdsl:qdrant:http://127.0.0.1:9", Map.of("grpcPort", 70000),
					System::getenv));
			raises("VN000", () -> registry.connect("vecdsl:qdrant:http://127.0.0.1:9", Map.of("timeoutSeconds", -1),
					System::getenv));
			raises("VN002", () -> registry.connect("vecdsl:qdrant:http://127.0.0.1:9", Map.of("apiKey", "x"), System::getenv));
			raises("VN002", () -> registry.connect("vecdsl:qdrant:http://user:secret@127.0.0.1:9"));
		});
		check("a closed port: open is lazy (as gRPC), isValid() false, a statement is VN000 (gRPC UNAVAILABLE)", () -> {
			try (Connection c = registry.connect("vecdsl:qdrant:http://127.0.0.1:9", Map.of("grpcPort", 9), System::getenv)) {
				require(!c.isValid(2000), "not valid");
				VdbcException e = raises("VN000", () -> c.execute("script x\nmake: create collection ao_none { primary id field id type int vector-field v type "
						+ "float_vector dim 2 metric cosine } if-not-exists\n", Map.of()));
				require(e.isTransient(), "transient " + e);
			}
		});
		check("translate keeps the vendor's message, status and exception: gRPC and REST statuses", () -> {
			Map<Status.Code, String> expected = Map.of(Status.Code.NOT_FOUND, "VE003", Status.Code.ALREADY_EXISTS, "VE002",
					Status.Code.RESOURCE_EXHAUSTED, "VE001", Status.Code.DEADLINE_EXCEEDED, "VT000", Status.Code.UNAVAILABLE,
					"VN000", Status.Code.PERMISSION_DENIED, "VE000");
			for (Map.Entry<Status.Code, String> e : expected.entrySet()) {
				StatusRuntimeException s = grpc(e.getKey(), "something");
				VendorFailure f = driver.translate(s);
				require(f.code().equals(e.getValue()) && f.vendorCode().equals("gRPC " + e.getKey().name())
						&& f.vendorMessage().equals(s.getMessage()), e.getKey() + ": " + f);
			}
			require(driver.translate(grpc(Status.Code.INVALID_ARGUMENT, "Wrong input: Collection `x` already exists!")).code()
					.equals("VE002"), "already exists");
			require(driver.translate(grpc(Status.Code.INVALID_ARGUMENT, "Not found: Collection `x` doesn't exist!")).code()
					.equals("VE003"), "doesn't exist");
			Map<String, String> rest = Map.of("404", "VE003", "409", "VE002", "503", "VE001", "408", "VT000", "500", "VE000");
			for (Map.Entry<String, String> e : rest.entrySet()) {
				VendorFailure f = driver.translate(new IllegalStateException("POST /collections/x/points/count: HTTP "
						+ e.getKey() + " {\"status\":{\"error\":\"x\"}}"));
				require(f.code().equals(e.getValue()) && f.vendorCode().equals("HTTP " + e.getKey()), e.getKey() + ": " + f);
			}
		});
		check("hits: id and score out of a search hit; the key field out of a record of get, scroll and sample", () -> {
			StatementPlan.CollectionInfo items = new StatementPlan.CollectionInfo("items", "sku", "int",
					Map.of("v", Map.of("metric", "cosine")));
			Map<String, Object> search = Map.of("$type", "VectorSearch", "collection", "items", "$norm", Map.of("score", true));
			RawResult.Hits hits = (RawResult.Hits) Raw.adapt(StatementResult.Kind.ROWS, search, Map.of("items", items),
					List.of(Map.of("id", 7, "score", 0.5, "sku", "kept", "title", "a")), false);
			require(hits.hits().get(0).key().equals(7) && hits.hits().get(0).score() == 0.5
					&& hits.hits().get(0).fields().equals(Map.of("sku", "kept", "title", "a")), "search " + hits);
			Map<String, Object> get = Map.of("$type", "GetById", "collection", "items");
			RawResult.Hits records = (RawResult.Hits) Raw.adapt(StatementResult.Kind.ROWS, get, Map.of("items", items),
					List.of(Map.of("sku", 8, "title", "b")), false);
			require(records.hits().get(0).key().equals(8) && records.hits().get(0).score() == null
					&& records.hits().get(0).fields().equals(Map.of("title", "b")), "get " + records);
		});
		check("wrap: VN004 for another client, VN000 for an unknown option; the REST endpoint from the channel's host", () -> {
			raises("VN004", () -> registry.wrap(new Object(), "qdrant", Map.of(), System::getenv));
			QdrantClient app = new QdrantClient(QdrantGrpcClient.newBuilder("127.0.0.1", 9, false).build());
			try {
				raises("VN000", () -> registry.wrap(app, "qdrant", Map.of("grpcPort", 1), System::getenv));
				try (Connection wrapped = registry.wrap(app, "qdrant", Map.of(), System::getenv)) {
					require(wrapped.unwrap(Object.class) == app, "unwrap");
					java.lang.reflect.Field field = wrapped.getClass().getDeclaredField("session");
					field.setAccessible(true);
					Object own = ((QdrantDriver.QdrantSession) field.get(wrapped)).own;
					require("http://127.0.0.1:6333".equals(Adopt.get(own, "rest")), "rest " + Adopt.get(own, "rest"));
				}
				require(!app.grpcClient().channel().isShutdown(), "the application's client stays open");
			} finally {
				app.close();
			}
		});
		serverCheck("qdrant_demo through the core: the statements of the server recording (results.json)", () -> {
			Map<String, Object> recorded = Json.parseObject(Files.readString(root.resolve(
					"vdbc-tck/expected/qdrant_demo/qdrant/results.json"), StandardCharsets.UTF_8));
			try (Connection c = registry.connect(url(), serverOptions(), System::getenv)) {
				PreparedStatement p = c.prepare(sample("qdrant_demo"));
				for (Diagnostic d : p.diagnostics()) {
					require(!"VI000".equals(d.code()), "prepare: " + d.message());
				}
				ExecutionResult r = p.execute();
				for (Object s : (List<Object>) recorded.get("statements")) {
					Map<String, Object> st = (Map<String, Object>) s;
					String label = String.valueOf(st.get("label"));
					StatementResult got = r.get(label);
					require(got.kind().name().equals(st.get("kind")), label + ": kind " + got.kind());
					if ("ROWS".equals(st.get("kind"))) {
						List<Object> keys = new ArrayList<>();
						for (Hit h : got.rows()) {
							keys.add(h.key());
						}
						List<Object> wantKeys = new ArrayList<>();
						for (Object row : (List<Object>) st.get("rows")) {
							wantKeys.add(((Map<String, Object>) row).get("key"));
						}
						require(keys.equals(wantKeys), label + ": " + keys + " vs " + wantKeys);
					} else if ("VALUE".equals(st.get("kind"))) {
						require(String.valueOf(st.get("value")).equals(String.valueOf(got.value())), label + ": " + got.value());
					}
				}
				java.lang.reflect.Field field = c.getClass().getDeclaredField("session");
				field.setAccessible(true);
				String version = driver.serverVersion((org.ftn.vecdsl.vdbc.spi.Session) field.get(c));
				require(version != null && version.startsWith("1.20"), "server version " + version);
			}
		});
		serverCheck("apiKeyEnv through the connection's resolver; with a wrong key the connection is not valid", () -> {
			String key = System.getenv(QdrantDriver.DEFAULT_API_KEY_ENV);
			Map<String, Object> options = new java.util.HashMap<>(serverOptions());
			options.put("apiKeyEnv", "VDBC_TEST_OTHER");
			try (Connection c = registry.connect(url(), options, name -> name.equals("VDBC_TEST_OTHER") ? key : null)) {
				require(c.isValid(5000), "valid through the named variable");
			}
			if (key != null && !key.isEmpty()) {
				try (Connection c = registry.connect(url(), options, name -> name.equals("VDBC_TEST_OTHER") ? "wrong" : null)) {
					require(!c.isValid(5000), "not valid with a wrong key");
				}
			}
		});
		serverCheck("two prepared programs share the connection's gRPC client", () -> {
			try (Connection c = registry.connect(url(), serverOptions(), System::getenv)) {
				c.execute("script a\nmake: create collection ao_shared { primary id field id type int vector-field v type "
						+ "float_vector dim 2 metric cosine } if-not-exists\nfill: insert into ao_shared values [ { id: 1, v: "
						+ "[1.0, 0.0] } ]\n", Map.of());
				ExecutionResult r = c.execute("script b\nmake: create collection ao_shared { primary id field id type int "
						+ "vector-field v type float_vector dim 2 metric cosine } if-not-exists\nhow: count in ao_shared\n"
						+ "gone: drop ao_shared if-exists\n", Map.of());
				require(Long.valueOf(1).equals(r.get("how").value()), "the second program sees the first's point");
			}
		});
		check("A JWT signed outside the program is the connection's api-key, sent unchanged over gRPC and REST", () -> {
			String token = jwt("vecdsl-local-key", "{\"access\":[{\"collection\":\"books\",\"access\":\"r\"}]}");
			List<String> grpcKeys = new CopyOnWriteArrayList<>();
			Server grpc = NettyServerBuilder.forAddress(new InetSocketAddress("127.0.0.1", 0)).fallbackHandlerRegistry(new HandlerRegistry() {
				@Override
				public ServerMethodDefinition<?, ?> lookupMethod(String method, String authority) {
					MethodDescriptor<byte[], byte[]> descriptor = MethodDescriptor.<byte[], byte[]>newBuilder().setType(MethodDescriptor.MethodType.UNARY)
							.setFullMethodName(method).setRequestMarshaller(BYTES).setResponseMarshaller(BYTES).build();
					return ServerMethodDefinition.create(descriptor, (call, headers) -> {
						grpcKeys.add(headers.get(Metadata.Key.of("api-key", Metadata.ASCII_STRING_MARSHALLER)));
						call.close(Status.UNIMPLEMENTED.withDescription("stub"), new Metadata());
						return new ServerCall.Listener<byte[]>() {
						};
					});
				}
			}).build().start();
			ShardStub rest = new ShardStub(List.of(0L, 1L), List.of());
			try (QdrantRuntime.Client client = QdrantRuntime.connect(Map.of("uri", rest.url(), "grpc_port", (long) grpc.getPort(), "api_key", token))) {
				try {
					QdrantRuntime.hasCollection(client, Map.of("name", "books"));
				} catch (RuntimeException expected) {
					require(String.valueOf(expected).contains("UNIMPLEMENTED"), "the stub answers UNIMPLEMENTED: " + expected);
				}
				QdrantRuntime.listObjects(client, Map.of("kind", "snapshots", "scope", "items"));
			} finally {
				grpc.shutdownNow();
				rest.close();
			}
			require(!grpcKeys.isEmpty() && grpcKeys.stream().allMatch(token::equals), "gRPC metadata api-key on every call (the client's version check included): " + grpcKeys.size() + " calls");
			require(!rest.keys.isEmpty() && rest.keys.stream().allMatch(token::equals), "REST header api-key on every request");
		});
		check("Scope shard is one snapshot per shard under the vecDSL name; listed, dropped shard by shard; a restore of "
				+ "it and a shard without a replica on this peer are refused before any snapshot", () -> {
			ShardStub rest = new ShardStub(List.of(0L, 1L), List.of());
			try (QdrantRuntime.Client client = QdrantRuntime.connect(Map.of("uri", rest.url(), "grpc_port", 1L))) {
				Map<String, Object> made = QdrantRuntime.createSnapshot(client, Map.of("name", "items", "snapshot", "byShard", "scope", "shard"));
				require(made.equals(Map.of("snapshot", "byShard", "shards", Map.of("0", "items-shard-0-0.snapshot", "1", "items-shard-1-0.snapshot"))),
						"result " + made);
				require(QdrantRuntime.listObjects(client, Map.of("kind", "snapshots", "scope", "items")).equals(List.of("byShard")), "listed");
				try {
					QdrantRuntime.restoreSnapshot(client, Map.of("name", "items", "snapshot", "byShard", "source", "items"));
					throw new AssertionError("a restore of a shard snapshot runs");
				} catch (QdrantRuntime.UnsupportedFeature refused) {
					require(refused.getMessage().startsWith("restoring a shard snapshot; a Qdrant restore recovers a collection snapshot"), refused.getMessage());
				}
				QdrantRuntime.dropSnapshot(client, Map.of("snapshot", "byShard"));
				require(rest.files.get(0L).isEmpty() && rest.files.get(1L).isEmpty(), "both shard snapshots deleted");
			} finally {
				rest.close();
			}
			ShardStub remote = new ShardStub(List.of(0L), List.of(0L, 1L));
			try (QdrantRuntime.Client client = QdrantRuntime.connect(Map.of("uri", remote.url(), "grpc_port", 1L))) {
				QdrantRuntime.createSnapshot(client, Map.of("name", "items", "snapshot", "byShard", "scope", "shard"));
				throw new AssertionError("a shard on another peer is snapshotted");
			} catch (QdrantRuntime.UnsupportedFeature refused) {
				require(refused.getMessage().startsWith("shard snapshots of shards [1] of items, which have no replica on this peer"), refused.getMessage());
				require(remote.created == 0, "no snapshot before the refusal");
			} finally {
				remote.close();
			}
		});
		check("The field limit helper counts max_size in UTF-8 bytes and max-length in characters, with a multi-byte value at the "
				+ "boundary; the messages of the Qdrant runtime", () -> {
			java.util.function.BiFunction<Map<String, Object>, String, String> outcome = (limits, value) -> {
				try {
					java.lang.reflect.Method check = QdrantRuntime.class.getDeclaredMethod("check", Map.class, Map.class);
					check.setAccessible(true);
					check.invoke(null, Map.of("limits", limits), Map.of("body", value));
					return null;
				} catch (java.lang.reflect.InvocationTargetException e) {
					return e.getCause() instanceof IllegalArgumentException refused ? refused.getMessage() : "unexpected: " + e.getCause();
				} catch (ReflectiveOperationException e) {
					return "unexpected: " + e;
				}
			};
			Map<String, Map<String, Object>> limits = Map.of("size", Map.of("body", Map.of("max_size", 4L)),
					"length", Map.of("body", Map.of("max_length", 3L)));
			// "\u00e9\u00e9" is 2 characters in 4 bytes: within max_size 4; "\u00e9\u00e9\u00e9" is 3 characters in 6 bytes: refused
			String[][] cases = {
					{"size", "\u00e9\u00e9", null},
					{"size", "\u00e9\u00e9\u00e9", "body is larger than 4 bytes"},
					{"size", "abc\u00e9", "body is larger than 4 bytes"},
					{"size", "abcd", null},
					{"length", "\u00e9\u00e9\u00e9", null},
					{"length", "\u00e9\u00e9\u00e9\u00e9", "body is longer than 3 characters"},
			};
			for (String[] probe : cases) {
				String message = outcome.apply(limits.get(probe[0]), probe[1]);
				if (!java.util.Objects.equals(probe[2], message)) {
					throw new AssertionError(probe[0] + " " + probe[1] + ": expected " + probe[2] + ", got " + message);
				}
			}
		});
		check("the payload fields and the named vectors an update sets to null are deleted; the primary key cannot be null", () -> {
			java.lang.reflect.Method cleared = QdrantRuntime.class.getDeclaredMethod("cleared", Map.class, Map.class, boolean.class);
			cleared.setAccessible(true);
			Map<String, Object> layout = Map.of("name", "marks", "key", "id", "vectors", List.of("v", "w"));
			Map<String, Object> record = new java.util.LinkedHashMap<>(Map.of("b", 7));
			record.put("a", null);
			record.put("w", null);
			require(cleared.invoke(null, layout, record, false).equals(List.of("a")), "payload fields");
			require(cleared.invoke(null, layout, record, true).equals(List.of("w")), "named vectors");
			record.put("id", null);
			try {
				cleared.invoke(null, layout, record, false);
				throw new AssertionError("a null primary key was accepted");
			} catch (java.lang.reflect.InvocationTargetException e) {
				require(e.getCause().getMessage().contains("cannot change the primary key id"), String.valueOf(e.getCause()));
			}
		});
		check("the result-shape clauses keep whole numbers beyond 2^53: two neighbours stay two groups and terms; a sum is refused", () -> {
			long base = 471396613845947751L;
			List<Object> hits = new java.util.ArrayList<>();
			for (long i = 0; i < 4; i++) {
				hits.add(Map.of("id", base + i, "score", 1.0 - i / 10.0, "n", base + i / 2));
			}
			java.util.function.Function<Map<String, Object>, Object> shaped = clause -> {
				Map<String, Object> spec = new java.util.HashMap<>(Map.of("limit", 10L, "score", "similarity", "keyField", "id", "output", List.of("n")));
				spec.putAll(clause);
				return QdrantRuntime.shape(null, Map.of("candidates", hits, "spec", spec, "vectors", List.of()));
			};
			String groups = String.valueOf(shaped.apply(Map.of("group", Map.of("field", List.of("n"), "size", 2L))));
			require(groups.contains("group=" + base + ",") && groups.contains("group=" + (base + 1) + ","), groups);
			String terms = String.valueOf(shaped.apply(Map.of("aggregations", List.of(Map.of("name", "t", "kind", "terms", "field", List.of("n"))))));
			require(terms.contains("{key=" + base + ", count=2}") && terms.contains("{key=" + (base + 1) + ", count=2}"), terms);
			try {
				shaped.apply(Map.of("aggregations", List.of(Map.of("name", "s", "kind", "sum", "field", List.of("n")))));
			} catch (UnsupportedOperationException e) {
				require(e.getMessage().contains("sum over the field n, which holds whole numbers beyond 9007199254740991"), e.getMessage());
				return;
			}
			throw new AssertionError("a sum was computed");
		});
		System.out.println("unit tests (java driver qdrant): " + passed + " passed, " + failed + " failed, " + skipped
				+ " skipped");
	}

	static String slowRows(int count) {
		Random random = new Random(7);
		StringBuilder out = new StringBuilder();
		for (int i = 1; i <= count; i++) {
			out.append("{\"id\": ").append(i).append(", \"title\": \"t").append(i).append("\", \"embedding\": [")
					.append(random.nextDouble()).append(", ").append(random.nextDouble()).append(", ")
					.append(random.nextDouble()).append(", ").append(random.nextDouble()).append("]}\n");
		}
		return out.toString();
	}

	private static final MethodDescriptor.Marshaller<byte[]> BYTES = new MethodDescriptor.Marshaller<>() {
		@Override
		public InputStream stream(byte[] value) {
			return new ByteArrayInputStream(value);
		}

		@Override
		public byte[] parse(InputStream stream) {
			try {
				return stream.readAllBytes();
			} catch (IOException e) {
				throw new UncheckedIOException(e);
			}
		}
	};

	/** An HS256 JSON Web Token as Qdrant's jwt_rbac reads it (signed with the API key), built without a JWT library. */
	static String jwt(String secret, String claims) throws Exception {
		Base64.Encoder url = Base64.getUrlEncoder().withoutPadding();
		String unsigned = url.encodeToString("{\"alg\":\"HS256\",\"typ\":\"JWT\"}".getBytes(StandardCharsets.UTF_8)) + "."
				+ url.encodeToString(claims.getBytes(StandardCharsets.UTF_8));
		Mac mac = Mac.getInstance("HmacSHA256");
		mac.init(new SecretKeySpec(secret.getBytes(StandardCharsets.UTF_8), "HmacSHA256"));
		return unsigned + "." + url.encodeToString(mac.doFinal(unsigned.getBytes(StandardCharsets.UTF_8)));
	}

	/**
	 * The REST calls of the shard snapshot path (MAPPING.md note 21) on one collection, items: collection info
	 * with its metadata, the metadata update, cluster info with local and remote shards, and shard snapshots created, listed
	 * and deleted. Not an engine: snapshot files are names in lists. Each request's api-key header is kept.
	 */
	static final class ShardStub implements AutoCloseable {

		final List<String> keys = new CopyOnWriteArrayList<>();
		final Map<Long, List<String>> files = new ConcurrentHashMap<>();
		final List<Long> local;
		final List<Long> remote;
		final HttpServer server;
		Map<String, Object> metadata = new LinkedHashMap<>();
		int created;
		private final Gson gson = new GsonBuilder().setObjectToNumberStrategy(ToNumberPolicy.LONG_OR_DOUBLE).serializeNulls().create();

		ShardStub(List<Long> local, List<Long> remote) throws IOException {
			this.local = local;
			this.remote = remote;
			local.forEach(shard -> files.put(shard, new CopyOnWriteArrayList<>()));
			server = HttpServer.create(new InetSocketAddress("127.0.0.1", 0), 0);
			server.createContext("/", this::answer);
			server.start();
		}

		String url() {
			return "http://127.0.0.1:" + server.getAddress().getPort();
		}

		@SuppressWarnings("unchecked")
		private synchronized void answer(HttpExchange exchange) throws IOException {
			keys.add(String.valueOf(exchange.getRequestHeaders().getFirst("api-key")));
			String method = exchange.getRequestMethod();
			String[] path = exchange.getRequestURI().getPath().split("/");
			String body = new String(exchange.getRequestBody().readAllBytes(), StandardCharsets.UTF_8);
			Object result;
			if (path.length == 2) {
				result = Map.of("collections", List.of(Map.of("name", "items")));
			} else if (path.length == 3 && method.equals("GET")) {
				result = Map.of("status", "green", "update_queue", Map.of("length", 0L), "config", Map.of("metadata", metadata));
			} else if (path.length == 3 && method.equals("PATCH")) {
				Map<String, Object> update = gson.fromJson(body, Map.class);
				Map<String, Object> merged = new LinkedHashMap<>(metadata);
				merged.putAll((Map<String, Object>) update.get("metadata"));
				metadata = merged;
				result = true;
			} else if (path.length == 4 && path[3].equals("cluster")) {
				result = Map.of("local_shards", local.stream().map(id -> Map.of("shard_id", id)).toList(),
						"remote_shards", remote.stream().map(id -> Map.of("shard_id", id)).toList());
			} else if (path.length == 4 && path[3].equals("snapshots")) {
				result = List.of();
			} else if (path.length == 6 && method.equals("POST")) {
				long shard = Long.parseLong(path[4]);
				String file = "items-shard-" + shard + "-" + files.get(shard).size() + ".snapshot";
				files.get(shard).add(file);
				created++;
				result = Map.of("name", file);
			} else if (path.length == 6) {
				result = files.getOrDefault(Long.parseLong(path[4]), List.of()).stream().map(name -> Map.of("name", name)).toList();
			} else if (path.length == 7 && method.equals("DELETE")) {
				files.get(Long.parseLong(path[4])).remove(path[6]);
				result = true;
			} else {
				result = null;
			}
			byte[] data = gson.toJson(Map.of("result", result == null ? Map.of() : result, "status", "ok")).getBytes(StandardCharsets.UTF_8);
			exchange.getResponseHeaders().add("Content-Type", "application/json");
			exchange.sendResponseHeaders(result == null ? 404 : 200, data.length);
			try (OutputStream out = exchange.getResponseBody()) {
				out.write(data);
			}
		}

		@Override
		public void close() {
			server.stop(0);
		}
	}

	public static void main(String[] args) throws Exception {
		QdrantDriverTests tests = new QdrantDriverTests();
		tests.run();
		System.exit(tests.failed == 0 ? 0 : 1);
	}
}
