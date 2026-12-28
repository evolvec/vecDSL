/*
 * VDBC 0.1 core for Java (io.github.evolvec.vecdsl:vecdsl-driver). Apache-2.0.
 */
package org.ftn.vecdsl.vdbc.core;

import java.lang.invoke.MethodHandle;
import java.util.ArrayList;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.concurrent.CopyOnWriteArrayList;
import java.util.function.Function;

import org.ftn.vecdsl.vdbc.Capabilities;
import org.ftn.vecdsl.vdbc.Connection;
import org.ftn.vecdsl.vdbc.Diagnostic;
import org.ftn.vecdsl.vdbc.ExecutionResult;
import org.ftn.vecdsl.vdbc.Listener;
import org.ftn.vecdsl.vdbc.PreparedStatement;
import org.ftn.vecdsl.vdbc.StatementInfo;
import org.ftn.vecdsl.vdbc.VdbcException;
import org.ftn.vecdsl.vdbc.spi.RawResult;
import org.ftn.vecdsl.vdbc.spi.RuntimeRefusal;
import org.ftn.vecdsl.vdbc.spi.Session;
import org.ftn.vecdsl.vdbc.spi.StatementPlan;
import org.ftn.vecdsl.vdbc.spi.VendorFailure;

/**
 * A connection to one target (SPEC 6.3): at level VDBC Core without a driver and a vendor client, at level VDBC
 * Execute over the session a vendor driver opened (from a URL, owning its client) or adopted (wrap, not owning it).
 */
public final class ConnectionImpl implements Connection {

	final String target;
	final DriverView driver;
	final Session session;
	final Function<String, String> env;
	final List<Listener> listeners = new CopyOnWriteArrayList<>();
	private volatile boolean closed;
	private final Deadline.Worker worker = new Deadline.Worker("vecdsl-connection");
	/** An abandoned vendor call that may still run on the session (D33). */
	private volatile Deadline.Call<?> busy;
	/** True after an abandoned write: the next execution re-validates the connection first (D33). */
	volatile boolean dirty;
	final Deadline.Deadlines deadlines;

	ConnectionImpl(String target, DriverView driver, Session session, Function<String, String> env) {
		this(target, driver, session, env, Deadline.Deadlines.DEFAULT);
	}

	ConnectionImpl(String target, DriverView driver, Session session, Function<String, String> env,
			Deadline.Deadlines deadlines) {
		this.target = target;
		this.driver = driver;
		this.session = session;
		this.env = env != null ? env : System::getenv;
		this.deadlines = deadlines != null ? deadlines : Deadline.Deadlines.DEFAULT;
	}

	void checkOpen() {
		if (closed) {
			throw Errors.state("VS000", "the connection is closed");
		}
	}

	@Override
	public String target() {
		checkOpen();
		return target;
	}

	@Override
	public Capabilities capabilities() {
		checkOpen();
		return new CapabilitiesImpl(target, driver, session);
	}

	@Override
	public PreparedStatement prepare(String text, PrepareOptions options) {
		checkOpen();
		PrepareOptions given = options == null ? PrepareOptions.DEFAULT : options;
		return Deadline.withPrepareDeadline(deadlines.prepareMs(), () -> statement(Pipeline.run(target, text, null,
				policy(given), given.nativeScore(), driver, listeners), given.nativeScore()));
	}

	@Override
	public PreparedStatement prepareIr(Map<String, Object> document, PrepareOptions options) {
		checkOpen();
		PrepareOptions given = options == null ? PrepareOptions.DEFAULT : options;
		return Deadline.withPrepareDeadline(deadlines.prepareMs(), () -> statement(Pipeline.run(target, null, document,
				policy(given), given.nativeScore(), driver, listeners), given.nativeScore()));
	}

	private static ConcealedPolicy policy(PrepareOptions options) {
		return options.concealed() == null ? ConcealedPolicy.ALLOW : options.concealed();
	}

	private PreparedStatement statement(Pipeline.Prepared prepared, boolean nativeScore) {
		if (driver != null) {
			Plans.attach(prepared, driver);
		}
		return new StatementImpl(prepared, this, nativeScore);
	}

	@Override
	public ExecutionResult execute(String text, Map<String, Object> parameters) {
		try (PreparedStatement statement = prepare(text)) {
			if (parameters != null) {
				statement.bindAll(parameters);
			}
			return statement.execute();
		}
	}

	@Override
	public void commit() {
		checkOpen();
	}

	@Override
	public void rollback() {
		checkOpen();
		throw Errors.capability("VC007", "transactions are not supported: a connection is always in autocommit mode");
	}

	@Override
	public boolean isValid(int timeoutMillis) {
		if (closed) {
			return false;
		}
		if (driver == null) {
			return true;
		}
		return probe(Deadline.positive(timeoutMillis, deadlines.validMs()), timeoutMillis);
	}

	/** The driver's positive check, within budgetMillis: a check that does not answer in time is false (D33). */
	private boolean probe(long budgetMillis, Integer timeoutMillis) {
		long end = Deadline.endAfter(budgetMillis);
		if (!awaitIdle(end)) {
			return false;
		}
		Deadline.Call<Boolean> call = worker.call(() -> driver.impl.isValid(session, timeoutMillis));
		if (call.waitUntil(end, null) != Deadline.Outcome.DONE) {
			busy = call;
			call.abandon(null);
			return false;
		}
		try {
			return Boolean.TRUE.equals(call.result());
		} catch (RuntimeException e) {
			return false;
		}
	}

	@Override
	public <T> T unwrap(Class<T> type) {
		checkOpen();
		Object client = session == null ? null : session.client();
		if (client == null) {
			throw Errors.of("VN004", "the connection has no vendor client (level VDBC Core, opened from a URL)", null,
					null, null);
		}
		if (!type.isInstance(client)) {
			throw Errors.of("VN004", "the vendor client is a " + client.getClass().getName() + ", not a "
					+ type.getName(), null, null, null);
		}
		return type.cast(client);
	}

	@Override
	public void addListener(Listener listener) {
		listeners.add(listener);
	}

	@Override
	public boolean isClosed() {
		return closed;
	}

	@Override
	public void close() {
		if (closed) {
			return;
		}
		closed = true;
		try {
			if (driver != null && session != null) {
				// D33: an abandoned call gets a short grace, then the client is closed under it; a driver close that
				// does not return within deadline.closeMs is abandoned, and close() returns
				long end = Deadline.endAfter(deadlines.closeMs());
				long grace = Deadline.endAfter(Deadline.CLOSE_GRACE_MS);
				awaitIdle(grace - end < 0 ? grace : end);
				Deadline.Call<Boolean> call = worker.call(() -> {
					driver.impl.close(session);
					return Boolean.TRUE;
				});
				if (call.waitUntil(end, null) == Deadline.Outcome.DONE) {
					call.result();
				} else {
					call.abandon(null);
				}
			}
		} finally {
			worker.stop();
			Events.emit(listeners, new Events.Builder("connection.close", target));
		}
	}

	@Override
	public String toString() {
		return "<Connection " + target + " " + (closed ? "closed" : "open") + " ("
				+ (driver == null ? "VDBC Core" : driver.conformance()) + ")>";
	}

	// ------------------------------------------------------------------------------------------------ execution

	/**
	 * A call abandoned at its deadline may still run on the session; the next call waits for it (SPEC 6.3, item 12),
	 * until end at most. True when the session is idle.
	 */
	private boolean awaitIdle(long end) {
		Deadline.Call<?> running = busy;
		if (running == null) {
			return true;
		}
		if (running.waitUntil(end, null) != Deadline.Outcome.DONE) {
			return false;
		}
		busy = null;
		return true;
	}

	/** An error of the class of code with one diagnostic (SPEC 8.1, 8.3). */
	VdbcException error(String code, String message, Diagnostic.Source source, String detail, StatementInfo statement,
			Diagnostic.VendorDetail vendor, Boolean transientFlag, Throwable cause) {
		Diagnostic diagnostic = new Diagnostic(Diagnostic.Severity.ERROR, code, detail != null ? detail : code, source,
				message, statement != null ? statement.index() : null, statement != null ? statement.label() : null,
				statement != null ? statement.construct() : null, null, null, null, vendor);
		return Errors.of(code, message, List.of(diagnostic), transientFlag, cause);
	}

	/**
	 * execute of the SPI with the error rules of SPEC 8.3 and 9.4, bounded by a deadline the core owns (SPEC 6.4,
	 * "Execution", item 6; D33): the statement's timeout when setTimeout set one (plus a grace when the driver passes
	 * it to the SDK), else the connection's deadline.statementMs. On expiry the worker is interrupted, the call is
	 * abandoned and the caller gets VT000; after cancel() the driver has a grace to stop the call, then VT002.
	 */
	RawResult callDriver(DriverView view, Plan plan, Map<String, Object> bindings, Context context,
			StatementInfo info) {
		long given = context.timeoutMillis() > 0 ? context.timeoutMillis() : 0;
		long budget = given > 0 ? given : deadlines.statementMs();
		if (given > 0 && view.features().timeout() == Capabilities.TimeoutEnforcement.VENDOR) {
			budget += Deadline.VENDOR_GRACE_MS;
		}
		long end = Deadline.endAfter(budget);
		Object label = info.label() != null ? info.label() : info.index();
		if (!awaitIdle(end)) {
			throw error("VT000", "statement " + label + " did not start before its deadline of " + budget
					+ " ms: an earlier call abandoned at its deadline still runs on the connection",
					Diagnostic.Source.DRIVER, Deadline.DETAIL, info, null, null, null);
		}
		if (dirty) {
			revalidate(end, info);
		}
		Deadline.Call<RawResult> call = worker.call(() -> driverExecute(view, plan, bindings, context, info));
		Deadline.Outcome outcome = call.waitUntil(end, context::cancelled);
		if (outcome == Deadline.Outcome.DONE) {
			return call.result();
		}
		busy = call;
		call.abandon(null);
		boolean writes = info.kind() != org.ftn.vecdsl.vdbc.StatementResult.Kind.ROWS
				&& info.kind() != org.ftn.vecdsl.vdbc.StatementResult.Kind.VALUE;
		if (writes) {
			dirty = true;
		}
		String effect = writes ? " A write abandoned this way may or may not be applied." : "";
		if (outcome == Deadline.Outcome.CANCELLED) {
			throw error("VT002", "statement " + label + " was cancelled; the driver did not stop the vendor call within "
					+ Deadline.CANCEL_GRACE_MS + " ms, so the core abandoned it." + effect, Diagnostic.Source.DRIVER,
					"vecdsl.cancelled", info, null, null, null);
		}
		throw error("VT000", "statement " + label + " exceeded its deadline of " + budget + " ms; the vendor call goes "
				+ "on in the background and its result is discarded." + effect, Diagnostic.Source.DRIVER,
				Deadline.DETAIL, info, null, null, null);
	}

	/**
	 * After an abandoned write the connection is possibly dirty: check it positively before the next statement;
	 * transactions are none in 0.1, so there is nothing to roll back (D33).
	 */
	private void revalidate(long end, StatementInfo info) {
		long budget = Math.min(deadlines.validMs(), Deadline.leftMillis(end));
		if (!probe(budget, null)) {
			throw error("VN001", "the connection is not valid after a write abandoned at its deadline (checked within "
					+ budget + " ms before statement " + (info.label() != null ? info.label() : info.index())
					+ "); close it and open a new one", Diagnostic.Source.DRIVER, "vecdsl.deadline.dirty", info, null,
					null, null);
		}
		dirty = false;
	}

	private RawResult driverExecute(DriverView view, Plan plan, Map<String, Object> bindings, Context context,
			StatementInfo info) {
		try {
			return view.impl.execute(session, plan, bindings, context);
		} catch (VdbcException error) {
			List<Diagnostic> diagnostics = error.getDiagnostics();
			if (!diagnostics.isEmpty() && diagnostics.get(0).statementIndex() == null) {
				List<Diagnostic> attributed = new ArrayList<>();
				for (Diagnostic d : diagnostics) {
					attributed.add(new Diagnostic(d.severity(), d.code(), d.detail(), d.source(), d.message(),
							info.index(), info.label(), d.construct() != null ? d.construct() : info.construct(),
							d.irPath(), d.range(), d.coverage(), d.vendor()));
				}
				throw Errors.of(error.getCode(), error.getMessage(), attributed, error.isTransient(), error.getCause());
			}
			throw error;
		} catch (RuntimeRefusal refusal) {
			String message = String.valueOf(refusal.getMessage());
			int at = message.indexOf(" is not supported for target ");
			String feature = at >= 0 ? message.substring(0, at) : message;
			throw error("VC003", message, Diagnostic.Source.DRIVER, feature, info, null, null,
					refusal.getCause() != null ? refusal.getCause() : refusal);
		} catch (RuntimeException failure) {
			if (context.cancelled()) {
				throw error("VT002", "statement " + (info.label() != null ? info.label() : info.index())
						+ " was cancelled (" + failure.getClass().getSimpleName() + ": " + failure.getMessage() + ")",
						Diagnostic.Source.DRIVER, "vecdsl.cancelled", info, null, null, failure);
			}
			throw vendorError(view, failure, info);
		}
	}

	/**
	 * A vendor exception translated by the driver (SPEC 8.3, "Vendor errors"): the VDBC code and transient flag are
	 * the driver's; the message, the vendor code and the exception stay the vendor's, the exception is the cause.
	 */
	VdbcException vendorError(DriverView view, Throwable failure, StatementInfo info) {
		VendorFailure translated;
		try {
			translated = view.impl.translate(failure);
			String code = String.valueOf(translated.code());
			if (!(code.startsWith("VE") || code.startsWith("VN") || code.startsWith("VT"))
					|| !Errors.CODES.contains(code)) {
				throw new IllegalArgumentException("translate returned the code " + code);
			}
		} catch (RuntimeException e) {
			return error("VI000", "the driver could not translate a vendor error (" + failure.getClass().getSimpleName()
					+ ": " + failure.getMessage() + "): " + e.getMessage(), Diagnostic.Source.DRIVER, null, info, null,
					null, failure);
		}
		Diagnostic.VendorDetail vendor = new Diagnostic.VendorDetail(translated.vendorCode(),
				String.valueOf(translated.vendorMessage()), failure.getClass().getName());
		String detail = translated.vendorCode() != null && !translated.vendorCode().isEmpty() ? translated.vendorCode()
				: translated.code();
		return error(translated.code(), String.valueOf(translated.vendorMessage()), Diagnostic.Source.VENDOR, detail,
				info, vendor, translated.transientFailure(), failure);
	}

	// ------------------------------------------------------------------------------------------------ plans

	/** Loading the generated module and planning every statement (SPEC 3.1, item 2; 6.4, step 6; 9.3). */
	static final class Plans {
		private Plans() {
		}

		static void attach(Pipeline.Prepared prepared, DriverView driver) {
			if (prepared.module == null || prepared.plans != null || prepared.unplanned() != null) {
				return;
			}
			ModuleCache.Key key = new ModuleCache.Key(prepared.irHash, prepared.target, Pipeline.HOST,
					prepared.toolchain, prepared.build);
			ClassLoader parent = driver.impl.getClass().getClassLoader();
			JavaModule.Loaded loaded;
			// the runtime identity check of SPEC 9.1 and D22: the driver's shipped runtime
			String mismatch = RuntimeIdentity.check(prepared.module, parent);
			if (mismatch != null) {
				if ("cache".equals(prepared.module.origin())) {
					ModuleCache.drop(prepared.module);
				}
				prepared.diagnostics.add(new Diagnostic(Diagnostic.Severity.WARNING, "VI000", "vecdsl.core.runtime",
						Diagnostic.Source.PLANNER, "the generated Java module of the program for " + prepared.target
								+ " cannot be loaded, so no statement can be executed: " + mismatch,
						null, null, null, null, null, null, null));
				return;
			}
			List<MethodHandle> handles = new ArrayList<>();
			try {
				loaded = JavaModule.load(prepared.module, key, parent);
				if (loaded.calls().size() != prepared.statements.size()) {
					throw new JavaModule.LoadFailure("the generated run method calls " + loaded.calls().size()
							+ " methods, the program has " + prepared.statements.size() + " statements",
							"vecdsl.core.load");
				}
				for (JavaModule.Call call : loaded.calls()) {
					handles.add(JavaModule.handle(loaded, call));
				}
			} catch (JavaModule.LoadFailure failure) {
				prepared.diagnostics.add(new Diagnostic(Diagnostic.Severity.WARNING, "VI000", failure.detail,
						Diagnostic.Source.PLANNER, "the generated Java module of the program for " + prepared.target
								+ " cannot be loaded, so no statement can be executed: " + failure.getMessage(),
						null, null, null, null, null, null, null));
				return;
			}
			Map<String, Map<String, Object>> declared = Ir.collections(Ir.map(prepared.ir.get("program")));
			List<Plan> plans = new ArrayList<>();
			for (int i = 0; i < prepared.statements.size(); i++) {
				Pipeline.Stmt statement = prepared.statements.get(i);
				Map<String, StatementPlan.CollectionInfo> collections = new LinkedHashMap<>();
				for (String name : referenced(statement.method, declared)) {
					collections.put(name, collectionInfo(declared.get(name)));
				}
				StatementInfo info = statement.info;
				plans.add(new Plan(info.index(), info.label(), info.construct(), info.kind(),
						java.util.Collections.unmodifiableMap(statement.method), java.util.Collections.unmodifiableMap(collections),
						info.parameters(), info.provenance(), handles.get(i)));
			}
			prepared.plans = List.copyOf(plans);
		}

		static StatementPlan.CollectionInfo collectionInfo(Map<String, Object> collection) {
			String name = String.valueOf(collection.get("name"));
			Object primary = collection.get("primaryKey");
			String keyField = primary instanceof String p && !p.isEmpty()
					? (p.contains(".") ? p.substring(p.indexOf('.') + 1) : p) : "id";
			String keyType = collection.get("idType") == null ? "" : String.valueOf(collection.get("idType"));
			Map<String, Map<String, Object>> vectors = new LinkedHashMap<>();
			for (Object f : Ir.list(collection.get("fields"))) {
				Map<String, Object> field = Ir.map(f);
				if (field == null) {
					continue;
				}
				if (keyField.equals(field.get("name")) && keyType.isEmpty()) {
					keyType = String.valueOf(field.get("type"));
				}
				if ("VectorField".equals(field.get("$type"))) {
					Map<String, Object> vector = new LinkedHashMap<>();
					vector.put("dimension", field.get("dimension"));
					vector.put("metric", field.get("metric"));
					vector.put("type", field.get("type"));
					vectors.put(String.valueOf(field.get("name")), java.util.Collections.unmodifiableMap(vector));
				}
			}
			return new StatementPlan.CollectionInfo(name, keyField, keyType.isEmpty() ? "unknown" : keyType,
					java.util.Collections.unmodifiableMap(vectors));
		}

		private static final List<String> KEYS = List.of("collection", "lookupCollection", "targetCollection", "into",
				"from");

		/** The names of the declared collections a statement refers to (own, lookups, steps), in document order. */
		static List<String> referenced(Map<String, Object> method, Map<String, Map<String, Object>> declared) {
			List<String> found = new ArrayList<>();
			Ir.walk(method, "", (path, node) -> {
				List<String> names = new ArrayList<>();
				if ("VectorCollection".equals(node.get("$type")) && node.get("name") instanceof String n) {
					names.add(n);
				} else {
					for (Map.Entry<String, Object> entry : node.entrySet()) {
						if (KEYS.contains(entry.getKey()) && entry.getValue() instanceof String value) {
							names.add(value.contains(".") ? value.substring(0, value.indexOf('.')) : value);
						}
					}
				}
				for (String name : names) {
					if (declared.containsKey(name) && !found.contains(name)) {
						found.add(name);
					}
				}
			});
			return found;
		}
	}
}
