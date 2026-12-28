/*
 * The Java host adapter of the VDBC TCK, its server targets. Apache-2.0.
 */
package org.ftn.vecdsl.vdbc.tck;

import java.io.BufferedReader;
import java.io.IOException;
import java.io.InputStreamReader;
import java.io.OutputStream;
import java.nio.charset.StandardCharsets;
import java.util.ArrayList;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;

import org.ftn.vecdsl.vdbc.core.Json;

/**
 * Server targets of the Java adapter (ADAPTER.md, "Server targets"): which connection URLs name a shared server, and the
 * reset between cases. The inventory and the reset are tcklib/servers.py itself, the one the Python adapter and the
 * recorder use, run in one long-lived Python helper process (VECDSL_TCK_PYTHON, else python3, else python, as the
 * kit's data), so the Java runs and the Python runs leave a server in the same state. That
 * Python needs the SDKs servers.py imports for the target: qdrant-client for Qdrant, psycopg for PostgreSQL.
 */
final class Servers {

	private Servers() {
	}

	/** The variables the drivers read by default, also the ones servers.py reads (never written to a log). */
	static final String QDRANT_KEY = "VECDSL_QDRANT_API_KEY";
	static final String QDRANT_GRPC_PORT = "VECDSL_QDRANT_GRPC_PORT";
	static final String PG_PASSWORD = "VECDSL_PGVECTOR_PASSWORD";

	/** tcklib/servers.py's is_server for the vendors that have a Java driver: Qdrant over HTTP, PostgreSQL. */
	static boolean isServer(String url) {
		String vendor = Execute.vendorOf(url);
		if (vendor.isEmpty()) {
			return false;
		}
		String part = url.split(":", 3)[2];
		return switch (vendor) {
		case "qdrant" -> part.startsWith("http://") || part.startsWith("https://");
		case "pgvector" -> part.startsWith("postgresql://") || part.startsWith("postgres://");
		case "chroma", "weaviate" -> ChromaWeaviate.isServer(vendor, part);
		case "milvus" -> MilvusElasticsearch.isServer(vendor, part);
		case "elasticsearch" -> MilvusElasticsearch.isServer(vendor, part);
		case "opensearch" -> OpenSearchRedis.isServer(vendor, part);
		case "redis" -> OpenSearchRedis.isServer(vendor, part);
		case "mongodb" -> MongodbVespa.isServer(vendor, part);
		case "vespa" -> MongodbVespa.isServer(vendor, part);
		case "pinecone", "oracledb" -> PineconeOracledb.isServer(vendor, part);
		default -> false;
		};
	}

	/**
	 * Connection options the kit adds for a server URL: Qdrant's gRPC port from VECDSL_QDRANT_GRPC_PORT, the variable of
	 * the generated Java programs, when it is set (the driver's default is 6334, the compose file's).
	 */
	static Map<String, Object> options(String url) {
		if (MongodbVespa.isVespaServer(url)) { // the config server from
			return MongodbVespa.options(url); // VECDSL_VESPA_CONFIG_URL, as the Python adapter's server_options
		}
		Map<String, Object> bl = PineconeOracledb.options(url); // the index host
		if (bl != null) { // from VECDSL_PINECONE_INDEX_HOST when it is set (the API mock)
			return bl;
		}
		Map<String, Object> au = ChromaWeaviate.options(url);
		if (au != null) {
			return au;
		}
		if (Execute.vendorOf(url).equals("qdrant") && isServer(url)) {
			String port = System.getenv(QDRANT_GRPC_PORT);
			if (port != null && !port.isBlank()) {
				return Map.of("grpcPort", Integer.parseInt(port.strip()));
			}
		}
		return Map.of();
	}

	private static final String HELPER = String.join("\n",
			"import json, sys, traceback",
			"sys.path.insert(0, sys.argv[1])",
			"from tcklib import servers",
			"print(json.dumps({'ready': True}), flush=True)",
			"for line in sys.stdin:",
			"    if not line.strip():",
			"        continue",
			"    request = json.loads(line)",
			"    try:",
			"        if request['op'] == 'inventory':",
			"            value = servers.inventory(request['url'])",
			"        else:",
			"            value = servers.reset(request['url'], request['before'])",
			"        print(json.dumps({'ok': True, 'value': value}), flush=True)",
			"    except Exception as error:",
			"        traceback.print_exc()",
			"        print(json.dumps({'ok': False, 'error': type(error).__name__ + ': ' + str(error)}), flush=True)",
			"");

	private static Process helper;
	private static BufferedReader answers;
	private static OutputStream requests;

	private static synchronized Object call(Map<String, Object> request) throws IOException {
		if (helper == null || !helper.isAlive()) {
			start();
		}
		requests.write((Json.write(request) + "\n").getBytes(StandardCharsets.UTF_8));
		requests.flush();
		String line = answers.readLine();
		if (line == null) {
			helper = null;
			throw new IOException("the servers.py helper ended (its errors are in the adapter's child log)");
		}
		Map<String, Object> answer = Json.parseObject(line);
		if (!Boolean.TRUE.equals(answer.get("ok"))) {
			throw new IOException(String.valueOf(answer.get("error")));
		}
		return answer.get("value");
	}

	private static void start() throws IOException {
		List<String> tried = new ArrayList<>();
		for (String python : Execute.Kit.pythons()) {
			try {
				ProcessBuilder builder = new ProcessBuilder(python, "-I", "-u", "-c", HELPER,
						Adapter.ROOT.resolve("vdbc-tck").toString());
				builder.redirectError(ProcessBuilder.Redirect.appendTo(Adapter.childLog().toFile()));
				Process process = builder.start();
				BufferedReader out = new BufferedReader(new InputStreamReader(process.getInputStream(), StandardCharsets.UTF_8));
				String first = out.readLine();
				if (first != null && first.contains("ready")) {
					helper = process;
					answers = out;
					requests = process.getOutputStream();
					Runtime.getRuntime().addShutdownHook(new Thread(process::destroy));
					return;
				}
				process.destroy();
				tried.add(python + " (no answer: tcklib/servers.py could not be imported)");
			} catch (IOException e) {
				tried.add(python + " (" + e.getMessage() + ")");
			}
		}
		throw new IOException("no Python runs tcklib/servers.py " + tried + " (set VECDSL_TCK_PYTHON)");
	}

	@SuppressWarnings("unchecked")
	static Map<String, Object> inventory(String url) throws IOException {
		Map<String, Object> request = new LinkedHashMap<>();
		request.put("op", "inventory");
		request.put("url", url);
		return (Map<String, Object>) call(request);
	}

	@SuppressWarnings("unchecked")
	static List<Object> reset(String url, Map<String, Object> before) throws IOException {
		Map<String, Object> request = new LinkedHashMap<>();
		request.put("op", "reset");
		request.put("url", url);
		request.put("before", before);
		return (List<Object>) call(request);
	}
}
