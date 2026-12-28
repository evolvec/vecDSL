/*
 * The VDBC TCK adapter for Java. Apache-2.0.
 */
package org.ftn.vecdsl.vdbc.tck;

import java.io.BufferedReader;
import java.io.IOException;
import java.io.InputStreamReader;
import java.io.OutputStream;
import java.nio.charset.StandardCharsets;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Locale;
import java.util.Map;
import java.util.concurrent.TimeUnit;

import org.ftn.vecdsl.vdbc.Connection;
import org.ftn.vecdsl.vdbc.PreparedStatement;
import org.ftn.vecdsl.vdbc.VdbcException;
import org.ftn.vecdsl.vdbc.core.Json;

/**
 * T-EXEC-8 and T-CONN-6 in the Java adapter (D33): core-owned deadlines measured through a real driver.
 * The cases are vdbc-tck/tcklib/deadlines.py's; the steps and bounds are those of the Python adapter's
 * vdbc-tck/tools/deadline_checks.py. Execute.java registers the two checks with one line each (T-EXEC-8 runs in the
 * case's folder, as T-EXEC-4, because tck_slow reads ../big.jsonl); for a server target the TCP proxy is
 * vdbc-tck/tools/stall_proxy.py, started with the Python that reads the kit (VECDSL_TCK_PYTHON, python3, python).
 */
final class Deadlines {

	private Deadlines() {
	}

	static final long BOUND_MS = 3000;
	static final long VENDOR_GRACE_MS = 2000;
	static final long CLOSE_GRACE_MS = 2000;
	static final Map<String, Object> STALL = Map.of("deadline.statementMs", 3000, "deadline.closeMs", 3000,
			"deadline.validMs", 2000, "deadline.connectMs", 3000);
	static final List<String> TRANSIENT_STOPS = List.of("VT000", "VT001", "VN000", "VN001", "VE001");

	/** tools/stall_proxy.py as a child process. */
	static final class StallProxy implements AutoCloseable {
		final Process process;
		final BufferedReader out;
		final Map<String, Object> answer;

		final Map<String, Object> options;

		/** A grpcPort among the options (Qdrant, Weaviate) is proxied too (--also) and replaced in options(). */
		StallProxy(String url, String mode, Map<String, Object> connectOptions) throws IOException {
			IOException last = null;
			Process started = null;
			Object grpc = connectOptions.get("grpcPort");
			List<String> command = new java.util.ArrayList<>(List.of("--url", url, "--mode", mode));
			if (grpc instanceof Integer) {
				command.addAll(List.of("--also", String.valueOf(grpc)));
			}
			for (String python : Execute.Kit.pythons()) {
				try {
					List<String> full = new java.util.ArrayList<>(List.of(python, Adapter.ROOT.resolve("vdbc-tck")
							.resolve("tools").resolve("stall_proxy.py").toString()));
					full.addAll(command);
					started = new ProcessBuilder(full).redirectError(ProcessBuilder.Redirect.DISCARD).start();
					break;
				} catch (IOException e) {
					last = e;
				}
			}
			if (started == null) {
				throw last != null ? last : new IOException("no Python interpreter for tools/stall_proxy.py");
			}
			process = started;
			out = new BufferedReader(new InputStreamReader(process.getInputStream(), StandardCharsets.UTF_8));
			String line = out.readLine();
			answer = line == null ? Map.of("error", "the proxy did not start") : Json.parseObject(line);
			Map<String, Object> mapped = new LinkedHashMap<>(connectOptions);
			if (grpc != null && answer.get("also") instanceof Map<?, ?> also && also.get(String.valueOf(grpc)) instanceof Number n) {
				mapped.put("grpcPort", n.intValue());
			}
			options = mapped;
		}

		String url() {
			Object url = answer.get("url");
			return url == null ? null : String.valueOf(url);
		}

		void freeze() throws IOException {
			OutputStream in = process.getOutputStream();
			in.write("freeze\n".getBytes(StandardCharsets.UTF_8));
			in.flush();
			out.readLine();
		}

		@Override
		public void close() {
			try {
				process.getOutputStream().close();
				if (!process.waitFor(10, TimeUnit.SECONDS)) {
					process.destroyForcibly();
				}
			} catch (IOException e) {
				process.destroyForcibly();
			} catch (InterruptedException e) {
				Thread.currentThread().interrupt();
				process.destroyForcibly();
			}
		}
	}

	static long since(long started) {
		return (System.nanoTime() - started) / 1_000_000;
	}

	static long timedClose(Connection connection) {
		long started = System.nanoTime();
		connection.close();
		return since(started);
	}

	static String detail(VdbcException e) {
		return e.getDiagnostics().isEmpty() ? null : e.getDiagnostics().get(0).detail();
	}

	static Map<String, Object> options(String url) {
		Map<String, Object> options = new LinkedHashMap<>(Servers.options(url));
		options.putAll(STALL);
		return options;
	}

	static String[] checkExec8(String url, String kase) throws Exception {
		String target = Execute.vendorOf(url);
		return kase.startsWith("slow") ? slow(url, target) : stall(url, target);
	}

	static String[] slow(String url, String target) throws Exception {
		try (Execute.Fresh fresh = new Execute.Fresh(url)) {
			Map<String, Object> opts = new LinkedHashMap<>(Servers.options(url));
			opts.put("deadline.closeMs", STALL.get("deadline.closeMs"));
			Connection connection = Adapter.Reg.R.connect(fresh.instance(), opts, System::getenv);
			String mode = connection.capabilities().features().orElseThrow().timeout().name().toLowerCase(Locale.ROOT);
			PreparedStatement prepared = connection.prepare(Execute.Kit.program("tck_slow"));
			prepared.execute("dropItems");
			prepared.execute("createItems");
			prepared.setTimeout(100);
			long started = System.nanoTime();
			VdbcException failure;
			try {
				prepared.execute("bulkLoad");
				connection.close();
				return new String[] {"fail", "the import finished within 100 ms; the check needs a slower statement"};
			} catch (VdbcException e) {
				Execute.record(e);
				failure = e;
			}
			long elapsed = since(started);
			long closing = timedClose(connection);
			long limit = 100 + ("vendor".equals(mode) ? VENDOR_GRACE_MS : 0) + BOUND_MS;
			long closeLimit = 3000 + CLOSE_GRACE_MS + BOUND_MS;
			boolean ok = "VT000".equals(failure.getCode()) && failure.isTransient() && elapsed <= limit
					&& closing <= closeLimit;
			return Execute.verdict(ok, target + " (features().timeout " + mode + "): a bulk import of 100000 rows with "
					+ "setTimeout(100) raised " + failure.getCode() + " (detail " + detail(failure) + ", transient "
					+ failure.isTransient() + ") after " + elapsed + " ms (bound " + limit + " ms); close() returned after "
					+ closing + " ms (bound " + closeLimit + " ms)");
		}
	}

	static String[] stall(String url, String target) throws Exception {
		if (!Servers.isServer(url)) {
			return new String[] {"skip", target + " is embedded: there is no network to stall (slow@ covers it)"};
		}
		VdbcException failure;
		long elapsed;
		long closing;
		String first;
		try (StallProxy proxy = new StallProxy(url, "forward", options(url))) {
			if (proxy.url() == null) {
				return new String[] {"skip", "the URL names no host and port to proxy: " + proxy.answer.get("error")};
			}
			Connection connection = Adapter.Reg.R.connect(proxy.url(), proxy.options, System::getenv);
			PreparedStatement prepared = connection.prepare(Execute.Kit.program(Execute.Kit.choice("readonly", target)));
			first = prepared.statements().get(0).label();
			prepared.execute(first); // the client's connection to the server goes through the proxy now
			proxy.freeze();
			long started = System.nanoTime();
			try {
				prepared.execute(first);
				elapsed = since(started);
				connection.close();
				return new String[] {"skip", target + ": " + first + " completed in " + elapsed + " ms with the proxy "
						+ "frozen: the SDK reached the server on a port the proxy does not carry"};
			} catch (VdbcException e) {
				Execute.record(e);
				elapsed = since(started);
				failure = e;
			}
			closing = timedClose(connection);
		}
		long limit = 3000 + BOUND_MS;
		long closeLimit = 3000 + CLOSE_GRACE_MS + BOUND_MS;
		boolean ok = TRANSIENT_STOPS.contains(failure.getCode()) && failure.isTransient() && elapsed <= limit
				&& closing <= closeLimit;
		return Execute.verdict(ok, target + ": " + first + " with the server's answers stopped (no setTimeout, "
				+ "deadline.statementMs 3000) raised " + failure.getCode() + " (detail " + detail(failure) + ") after "
				+ elapsed + " ms (bound " + limit + " ms); close() returned after " + closing + " ms (bound " + closeLimit
				+ " ms)");
	}

	static String[] checkConn6(String url, String kase) throws Exception {
		String target = Execute.vendorOf(url);
		if (kase.startsWith("bounded")) {
			return bounded(url, target);
		}
		if (!Servers.isServer(url)) {
			return new String[] {"skip", target + " is embedded: there is no server to hold the connection (bounded@ "
					+ "covers it)"};
		}
		long opened;
		long checked;
		long closing;
		boolean valid;
		try (StallProxy proxy = new StallProxy(url, "blackhole", options(url))) {
			if (proxy.url() == null) {
				return new String[] {"skip", "the URL names no host and port to proxy: " + proxy.answer.get("error")};
			}
			long started = System.nanoTime();
			Connection connection;
			try {
				connection = Adapter.Reg.R.connect(proxy.url(), proxy.options, System::getenv);
			} catch (VdbcException e) {
				Execute.record(e);
				long elapsed = since(started);
				long limit = 3000 + BOUND_MS;
				boolean ok = TRANSIENT_STOPS.contains(e.getCode()) && e.isTransient() && elapsed <= limit;
				return Execute.verdict(ok, target + ": connect to a server that never answers raised " + e.getCode()
						+ " after " + elapsed + " ms (bound " + limit + " ms)");
			}
			opened = since(started);
			started = System.nanoTime();
			valid = connection.isValid(0);
			checked = since(started);
			closing = timedClose(connection);
		}
		if (valid) {
			return new String[] {"skip", target + ": connect and isValid() succeeded through a proxy that never answers: the "
					+ "SDK reached the server on a port the proxy does not carry (a gRPC or config port named apart from the URL)"};
		}
		long validLimit = 2000 + BOUND_MS;
		long closeLimit = 3000 + CLOSE_GRACE_MS + BOUND_MS;
		boolean ok = !valid && checked <= validLimit && closing <= closeLimit;
		return Execute.verdict(ok, target + ": connect to a server that never answers returned after " + opened
				+ " ms (the SDK connects lazily); isValid() was " + valid + " after " + checked + " ms (bound " + validLimit
				+ " ms); close() returned after " + closing + " ms (bound " + closeLimit + " ms)");
	}

	static String[] bounded(String url, String target) throws Exception {
		try (Execute.Fresh fresh = new Execute.Fresh(url)) {
			long started = System.nanoTime();
			Connection connection = Adapter.Reg.R.connect(fresh.instance(), options(url), System::getenv);
			long opened = since(started);
			started = System.nanoTime();
			boolean valid = connection.isValid(1000);
			long checked = since(started);
			long closing = timedClose(connection);
			long[] limits = {3000 + BOUND_MS, 1000 + BOUND_MS, 3000 + CLOSE_GRACE_MS + BOUND_MS};
			boolean ok = valid && opened <= limits[0] && checked <= limits[1] && closing <= limits[2];
			return Execute.verdict(ok, target + ": connect " + opened + " ms (bound " + limits[0] + "), isValid(1000) "
					+ valid + " after " + checked + " ms (bound " + limits[1] + "), close() " + closing + " ms (bound "
					+ limits[2] + ")");
		}
	}
}
