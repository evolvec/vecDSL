/*
 * VDBC 0.1 core for Java (io.github.evolvec.vecdsl:vecdsl-driver). Apache-2.0.
 */
package org.ftn.vecdsl.vdbc.core;

import java.io.FileOutputStream;
import java.io.IOException;
import java.io.OutputStream;
import java.io.PrintStream;
import java.nio.charset.StandardCharsets;
import java.util.ArrayList;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.function.Function;
import java.util.function.Supplier;

/**
 * The in-process toolchain (SPEC 3.2, item 1; 3.3; D16): the Xtext runtime, linker, validator, IR writer and the
 * fourteen generators run in the core's JVM through the entry point {@code vecdsl serve} uses,
 * {@code org.ftn.vecDSL.cli.Server.handle(String)} over {@code org.ftn.vecDSL.cli.Toolchain}: one JSON-RPC request in,
 * one response out, the shapes of vecdsl-cli/PROTOCOL.md. There is no process: one Toolchain (one Guice injector) per
 * JVM, created lazily on the first request ({@code toolchain.start}), shared by every connection and thread.
 *
 * <p>
 * Requests are served one at a time under one fair lock (the 0.1 limit of D15: the generators read their selection
 * from system properties, so one JVM generates one program at a time); the server's own lock is the second guard.
 * Every prepare request loads its program in a resource set of its own (the server does, G3-1), so no state passes from
 * one prepare to the next. A request that fails in the toolchain (JSON-RPC -32000, or an exception or linkage error
 * raised by the toolchain's classes, the jar missing from the class path included) is a {@link Failure}, which the core
 * reports as VI000.
 */
public final class ToolchainBridge {

	/** A failure of the toolchain; detail is the diagnostic's detail, rpcCode the JSON-RPC error code if any. */
	public static final class Failure extends RuntimeException {
		private static final long serialVersionUID = 1L;
		final String detail;
		final Integer rpcCode;

		Failure(String message, String detail, Integer rpcCode, Throwable cause) {
			super(message, cause);
			this.detail = detail;
			this.rpcCode = rpcCode;
		}

		public String detail() {
			return detail;
		}

		public Integer rpcCode() {
			return rpcCode;
		}
	}

	/** One request as the bridge served it: monotonic start and end, the thread, the outcome. */
	public record Served(String method, long beginNanos, long endNanos, String thread, boolean ok) {
	}

	/** The one bridge of the JVM. */
	public static final ToolchainBridge BRIDGE = new ToolchainBridge();

	static final String LOG_ENV = "VECDSL_TOOLCHAIN_LOG";
	static final String PROTOCOL = "1";

	/**
	 * One exchange at a time. A semaphore, not a lock: the worker thread that runs an exchange releases it when the
	 * exchange ends, also after its caller gave up at a deadline, so a later request never runs on the in-process
	 * toolchain while an abandoned one still does (D33).
	 */
	private final java.util.concurrent.Semaphore lock = new java.util.concurrent.Semaphore(1, true);
	private Function<String, String> server;
	private Map<String, Object> initialize;
	private int starts;
	private long injectorNanos;
	private final List<Served> served = new ArrayList<>();
	private long ids;

	/** Tests: replace the toolchain (a function from request line to response line), or null for the real one. */
	private Supplier<Function<String, String>> factory;
	private java.util.function.Consumer<Map<String, Object>> validator;
	private final List<java.util.function.BiConsumer<String, Map<String, Object>>> listeners = new ArrayList<>();

	private ToolchainBridge() {
	}

	void onEvent(java.util.function.BiConsumer<String, Map<String, Object>> listener) {
		listeners.add(listener);
	}

	void setValidator(java.util.function.Consumer<Map<String, Object>> check) {
		this.validator = check;
	}

	/** Tests only: a toolchain of their own (null restores the real one); the next request creates it. */
	public void replaceForTests(Supplier<Function<String, String>> replacement) {
		lock.acquireUninterruptibly();
		try {
			factory = replacement;
			server = null;
			initialize = null;
		} finally {
			lock.release();
		}
	}

	/** How many toolchains (injectors) this JVM created. */
	public int starts() {
		return starts;
	}

	/** The time the first toolchain creation took (the injector and the initialize request), in nanoseconds. */
	public long startNanos() {
		return injectorNanos;
	}

	public List<Served> served() {
		synchronized (served) {
			return List.copyOf(served);
		}
	}

	private static PrintStream logStream() {
		String path = System.getenv(LOG_ENV);
		if (path != null && !path.isEmpty()) {
			try {
				return new PrintStream(new FileOutputStream(path, true), true, StandardCharsets.UTF_8);
			} catch (IOException e) {
				// fall through to the discarding stream
			}
		}
		return new PrintStream(OutputStream.nullOutputStream(), true, StandardCharsets.UTF_8);
	}

	/** The real toolchain: vecdsl-cli's Server over one Toolchain, the classes of the jar on the class path. */
	private static Function<String, String> realServer() {
		org.ftn.vecDSL.cli.Server s = new org.ftn.vecDSL.cli.Server(new org.ftn.vecDSL.cli.Toolchain(), logStream());
		return s::handle;
	}

	private void emit(String name, Map<String, Object> data) {
		for (var listener : List.copyOf(listeners)) {
			try {
				listener.accept(name, data);
			} catch (RuntimeException e) {
				// never changes the outcome
			}
		}
	}

	private Map<String, Object> ensure() {
		if (server != null && initialize != null) {
			return initialize;
		}
		long begin = System.nanoTime();
		Function<String, String> created;
		try {
			created = factory != null ? factory.get() : realServer();
		} catch (LinkageError | RuntimeException e) {
			throw new Failure("the vecDSL toolchain is not on the class path or cannot be created (the vecdsl-cli jar, "
					+ "SPEC 3.2): " + e, "vecdsl.toolchain.not-found", null, e);
		}
		starts++;
		Map<String, Object> data = new LinkedHashMap<>();
		data.put("pid", ProcessHandle.current().pid());
		data.put("origin", "in-process");
		emit("toolchain.start", data);
		server = created;
		Map<String, Object> answer;
		try {
			answer = exchange("initialize", null);
		} catch (Failure f) {
			server = null;
			throw f;
		}
		if (!PROTOCOL.equals(answer.get("protocol"))) {
			server = null;
			throw new Failure("the toolchain speaks protocol " + answer.get("protocol") + ", the core speaks "
					+ PROTOCOL, "vecdsl.toolchain.protocol", null, null);
		}
		if (validator != null) {
			try {
				validator.accept(answer);
			} catch (Failure f) {
				server = null;
				throw f;
			}
		}
		initialize = answer;
		if (starts == 1) {
			injectorNanos = System.nanoTime() - begin;
		}
		return answer;
	}

	/** The initialize answer, creating the toolchain when needed (bounded by the default prepare deadline). */
	public Map<String, Object> initialize() {
		return initialize(Deadline.prepareEnd());
	}

	/** The initialize answer, creating the toolchain when needed, by end (System.nanoTime) at the latest. */
	public Map<String, Object> initialize(long end) {
		return bounded("initialize", end, () -> new LinkedHashMap<>(ensure()));
	}

	/** One request; raises Failure for an error answer or a toolchain that cannot be reached. */
	public Map<String, Object> request(String method, Map<String, Object> params) {
		return request(method, params, Deadline.prepareEnd());
	}

	/**
	 * One request, answered by end (System.nanoTime) at the latest; otherwise Failure with detail vecdsl.deadline. The
	 * in-process toolchain cannot be stopped: the exchange goes on in its worker, which holds the toolchain until it
	 * ends, and a later request waits for it within its own deadline (D33).
	 */
	public Map<String, Object> request(String method, Map<String, Object> params, long end) {
		String caller = Thread.currentThread().getName();
		return bounded(method, end, () -> {
			ensure();
			long begin = System.nanoTime();
			boolean ok = false;
			try {
				Map<String, Object> result = exchange(method, params);
				ok = true;
				return result;
			} finally {
				synchronized (served) {
					served.add(new Served(method, begin, System.nanoTime(), caller, ok));
				}
			}
		});
	}

	private <T> T bounded(String method, long end, Supplier<T> work) {
		boolean acquired;
		try {
			acquired = lock.tryAcquire(Math.max(0, end - System.nanoTime()), java.util.concurrent.TimeUnit.NANOSECONDS);
		} catch (InterruptedException e) {
			Thread.currentThread().interrupt();
			acquired = false;
		}
		if (!acquired) {
			throw new Failure("the toolchain was busy with another request until the deadline of " + method,
					Deadline.DETAIL, null, null);
		}
		Deadline.Call<T> call;
		try {
			call = new Deadline.Call<>(() -> {
				try {
					return work.get();
				} finally {
					lock.release();
				}
			}, "vecdsl-toolchain");
		} catch (RuntimeException | Error e) {
			lock.release();
			throw e;
		}
		if (call.waitUntil(end, null) != Deadline.Outcome.DONE) {
			// never interrupted: an interrupt closes the NIO channels the in-process toolchain may be reading
			call.abandon(null, false);
			throw new Failure("the toolchain did not answer " + method + " before the deadline; the in-process "
					+ "toolchain finishes the request in the background and serves the next one after it",
					Deadline.DETAIL, null, null);
		}
		return call.result();
	}

	@SuppressWarnings("unchecked")
	private Map<String, Object> exchange(String method, Map<String, Object> params) {
		Map<String, Object> message = new LinkedHashMap<>();
		message.put("jsonrpc", "2.0");
		message.put("id", ++ids);
		message.put("method", method);
		if (params != null) {
			message.put("params", params);
		}
		String line = Json.write(message);
		String response;
		try {
			response = server.apply(line);
		} catch (LinkageError | RuntimeException e) {
			throw new Failure("the toolchain failed the request " + method + ": " + e, "vecdsl.toolchain.error",
					-32000, e);
		}
		if (response == null) {
			throw new Failure("the toolchain gave no answer to " + method, "vecdsl.toolchain.protocol", null, null);
		}
		Map<String, Object> answer;
		try {
			answer = Json.parseObject(response);
		} catch (IllegalArgumentException e) {
			throw new Failure("the toolchain wrote an answer that is not JSON: "
					+ response.substring(0, Math.min(120, response.length())), "vecdsl.toolchain.protocol", null, e);
		}
		if (answer.containsKey("error")) {
			Map<String, Object> error = answer.get("error") instanceof Map<?, ?> m ? (Map<String, Object>) m : Map.of();
			Object code = error.get("code");
			Integer rpc = code instanceof Number n ? n.intValue() : null;
			throw new Failure(method + ": " + error.get("message") + " (JSON-RPC " + code + ")",
					"vecdsl.toolchain.error", rpc, null);
		}
		Object result = answer.get("result");
		return result instanceof Map<?, ?> m ? (Map<String, Object>) m : new LinkedHashMap<>();
	}
}
