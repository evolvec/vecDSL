/*
 * VDBC 0.1 core for Java (io.github.evolvec.vecdsl:vecdsl-driver). Apache-2.0.
 */
package org.ftn.vecdsl.vdbc.core;

import java.math.BigInteger;
import java.util.ArrayList;
import java.util.Collection;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.concurrent.atomic.AtomicBoolean;

import org.ftn.vecdsl.vdbc.Diagnostic;
import org.ftn.vecdsl.vdbc.ExecutionResult;
import org.ftn.vecdsl.vdbc.ParameterInfo;
import org.ftn.vecdsl.vdbc.PreparedStatement;
import org.ftn.vecdsl.vdbc.SparseVector;
import org.ftn.vecdsl.vdbc.StatementInfo;
import org.ftn.vecdsl.vdbc.StatementResult;
import org.ftn.vecdsl.vdbc.VdbcException;
import org.ftn.vecdsl.vdbc.spi.RawResult;

/**
 * A prepared program of a connection (SPEC 6.4): bound and executed any number of times. The binding rules, the
 * pre-flight check, the stop rule and the result normalization are those of the Python core's PreparedStatement.
 */
public final class StatementImpl extends PreparedImpl implements PreparedStatement {

	private final ConnectionImpl connection;
	private final Map<String, Object> bindings = new LinkedHashMap<>();
	private long timeoutMillis;
	private long maxRows;
	final boolean nativeScore;
	private final AtomicBoolean cancel = new AtomicBoolean();

	StatementImpl(Pipeline.Prepared prepared, ConnectionImpl connection, boolean nativeScore) {
		super(prepared);
		this.connection = connection;
		this.nativeScore = nativeScore;
	}

	private Pipeline.Prepared checkOpen() {
		connection.checkOpen();
		return state();
	}

	// ------------------------------------------------------------------------------------------------ binding

	@Override
	public PreparedStatement bind(String name, Object value) {
		Pipeline.Prepared prepared = checkOpen();
		ParameterInfo parameter = null;
		for (ParameterInfo p : prepared.parameters) {
			if (p.name().equals(name)) {
				parameter = p;
			}
		}
		if (parameter == null) {
			List<String> names = new ArrayList<>();
			for (ParameterInfo p : prepared.parameters) {
				names.add(p.name());
			}
			throw bindingError("VB001", "the program declares no parameter $" + name + " (declared: "
					+ (names.isEmpty() ? "none" : String.join(", ", names)) + ")", name, null);
		}
		if (!typeOk(parameter.type(), value)) {
			throw bindingError("VB002", "$" + name + " is declared " + Pipeline.paramTypeName(parameter.type())
					+ "; a " + typeName(value) + " value cannot be bound to it", name, null);
		}
		if (parameter.type() == ParameterInfo.ParamType.VECTOR) {
			int length = length(value);
			for (Ir.VectorUse use : prepared.vectorUses) {
				if (use.parameter().equals(name) && length != use.dimension()) {
					StatementInfo statement = prepared.statements.get(use.statement()).info;
					throw bindingError("VB005", "$" + name + " has " + length + " elements; statement "
							+ (statement.label() != null ? statement.label() : String.valueOf(use.statement()))
							+ " uses it as the query vector of " + use.field() + ", which has dimension "
							+ use.dimension(), name, statement);
				}
			}
		}
		bindings.put(name, binary32Value(parameter, value, prepared.binary32Fields.getOrDefault(name, List.of()), name));
		return this;
	}

	/**
	 * The nearest binary32 value of a number, widened to a double (Python's struct and TypeScript's
	 * Math.fround give the same value). A finite number outside the binary32 range is VB002, as every typed engine
	 * refuses it. An integral value that binary32 holds exactly is returned as it was bound.
	 */
	static Object binary32(Object item, String name) {
		if (!(item instanceof Number number)) {
			return item;
		}
		double value = number instanceof java.math.BigDecimal decimal ? decimal.doubleValue()
				: number instanceof java.math.BigInteger integer ? integer.doubleValue() : number.doubleValue();
		if (!Double.isFinite(value)) {
			if (item instanceof java.math.BigInteger || item instanceof java.math.BigDecimal) {
				throw outOfRange(item, name);
			}
			return item;
		}
		double rounded = (float) value;
		if (Double.isInfinite(rounded)) {
			throw outOfRange(item, name);
		}
		return rounded == value && (item instanceof Integer || item instanceof Long || item instanceof Short
				|| item instanceof Byte) && (long) rounded == number.longValue() ? item : (Object) rounded;
	}

	private static VdbcException outOfRange(Object item, String name) {
		return bindingError("VB002", "$" + name + " holds " + item + ", which is outside the range of float (binary32, at most "
				+ "3.4028235e38 in magnitude)", name, null);
	}

	/**
	 * A bound value as the program receives it: a float parameter is rounded to the nearest
	 * binary32 value; a records parameter has the values of the float fields (and the items of array fields of element
	 * type float) of the collections it is written into rounded the same way.
	 */
	static Object binary32Value(ParameterInfo parameter, Object value, List<String> fields, String name) {
		if (parameter.type() == ParameterInfo.ParamType.FLOAT) {
			return binary32(value, name);
		}
		if (parameter.type() != ParameterInfo.ParamType.RECORDS || fields.isEmpty() || !(value instanceof List<?> records)) {
			return value;
		}
		List<Object> result = new ArrayList<>();
		for (Object record : records) {
			if (!(record instanceof Map<?, ?> map)) {
				result.add(record);
				continue;
			}
			Map<Object, Object> copied = new LinkedHashMap<>(map);
			for (String field : fields) {
				Object item = copied.get(field);
				if (item instanceof List<?> items) {
					List<Object> rounded = new ArrayList<>();
					for (Object element : items) {
						rounded.add(binary32(element, name));
					}
					copied.put(field, rounded);
				} else if (item != null) {
					copied.put(field, binary32(item, name));
				}
			}
			result.add(copied);
		}
		return result;
	}

	/** The validator's refusal of a comparison with null (VecDSLValidator.CMP_NULL_LITERAL). */
	static final String NULL_COMPARISON_CODE = "wf.cmp.nullLiteral";
	static final String NULL_COMPARISON = "comparison with null is constant; use is_null or is_not_null";

	static VdbcException bindingError(String code, String message, String parameter, StatementInfo statement) {
		Diagnostic diagnostic = new Diagnostic(Diagnostic.Severity.ERROR, code, code, Diagnostic.Source.BINDER, message,
				statement != null ? statement.index() : null, statement != null ? statement.label() : null, null, null,
				null, null, null);
		return new Errors.BindingError(code, message, List.of(diagnostic), parameter);
	}

	@Override
	public PreparedStatement bindAll(Map<String, Object> parameters) {
		parameters.forEach(this::bind);
		return this;
	}

	@Override
	public void clearBindings() {
		checkOpen();
		bindings.clear();
	}

	/** The values a statement would receive: the bound value, else the declared default (SPEC 6.4, Binding). */
	public Map<String, Object> effectiveBindings(String label) {
		return effective(select(label));
	}

	Map<String, Object> effective(Pipeline.Stmt statement) {
		Pipeline.Prepared prepared = checkOpen();
		Map<String, ParameterInfo> defaults = new LinkedHashMap<>();
		for (ParameterInfo p : prepared.parameters) {
			defaults.put(p.name(), p);
		}
		Map<String, Object> values = new LinkedHashMap<>();
		for (String name : statement.info.parameters()) {
			if (bindings.containsKey(name)) {
				values.put(name, bindings.get(name));
			} else if (defaults.containsKey(name) && defaults.get(name).hasDefault()) {
				values.put(name, binary32Value(defaults.get(name), defaults.get(name).defaultValue(),
						prepared.binary32Fields.getOrDefault(name, List.of()), name));
			}
		}
		return values;
	}

	private static boolean finite(Object value) {
		if (!(value instanceof Number)) {
			return false;
		}
		if (value instanceof Double d) {
			return Double.isFinite(d);
		}
		if (value instanceof Float f) {
			return Float.isFinite(f);
		}
		return true;
	}

	private static boolean integral(Object value) {
		return value instanceof Long || value instanceof Integer || value instanceof Short || value instanceof Byte
				|| value instanceof BigInteger;
	}

	private static boolean numbers(Object value) {
		if (value instanceof float[] || value instanceof double[]) {
			return true;
		}
		if (value instanceof List<?> list) {
			return list.stream().allMatch(StatementImpl::finite);
		}
		return false;
	}

	static int length(Object value) {
		if (value instanceof float[] f) {
			return f.length;
		}
		if (value instanceof double[] d) {
			return d.length;
		}
		return value instanceof Collection<?> c ? c.size() : -1;
	}

	static boolean isJson(Object value, int depth) {
		if (depth > 200) {
			return false;
		}
		if (value == null || value instanceof Boolean || value instanceof String) {
			return true;
		}
		if (value instanceof Number) {
			return finite(value);
		}
		if (value instanceof List<?> list) {
			return list.stream().allMatch(v -> isJson(v, depth + 1));
		}
		if (value instanceof Map<?, ?> map) {
			return map.entrySet().stream().allMatch(e -> e.getKey() instanceof String && isJson(e.getValue(), depth + 1));
		}
		return false;
	}

	/** The host types of SPEC 6.4, "Binding", Java column. */
	static boolean typeOk(ParameterInfo.ParamType kind, Object value) {
		return switch (kind) {
		case VECTOR -> numbers(value);
		case SPARSE_VECTOR -> {
			if (value instanceof SparseVector sparse) {
				yield sparse.indices() != null && sparse.values() != null
						&& sparse.indices().length == sparse.values().length;
			}
			yield value instanceof Map<?, ?> map && map.entrySet().stream()
					.allMatch(e -> integral(e.getKey()) && finite(e.getValue()));
		}
		case MULTI_VECTOR -> value instanceof float[][]
				|| (value instanceof List<?> rows && rows.stream().allMatch(StatementImpl::numbers));
		case TEXT -> value instanceof String;
		case INT -> integral(value);
		case FLOAT -> finite(value);
		case BOOL -> value instanceof Boolean;
		case STRING_LIST -> value instanceof List<?> list && list.stream().allMatch(v -> v instanceof String);
		case RECORDS -> value instanceof List<?> list && list.stream().allMatch(
				r -> r instanceof Map<?, ?> map && map.keySet().stream().allMatch(k -> k instanceof String));
		case JSON -> isJson(value, 0);
		};
	}

	static String typeName(Object value) {
		return value == null ? "null" : value.getClass().getSimpleName();
	}

	@Override
	public void setTimeout(long milliseconds) {
		checkOpen();
		timeoutMillis = milliseconds;
	}

	@Override
	public void setMaxRows(long rows) {
		checkOpen();
		maxRows = rows;
	}

	@Override
	public void cancel() {
		DriverView driver = connection.driver;
		if (driver == null || !driver.features().cancel()) {
			throw Errors.capability("VC007", "the connection's driver cannot cancel a statement");
		}
		cancel.set(true);
	}

	// ------------------------------------------------------------------------------------------------ execution

	@Override
	public ExecutionResult execute(ExecuteOptions options) {
		ExecuteOptions given = options == null ? ExecuteOptions.DEFAULT : options;
		Pipeline.Prepared prepared = checkOpen();
		return (ExecutionResult) run(new ArrayList<>(prepared.statements), given.onError(), false);
	}

	@Override
	public StatementResult execute(String label) {
		checkOpen();
		return (StatementResult) run(List.of(select(label)), OnError.STOP, true);
	}

	@Override
	public StatementResult execute(int index) {
		checkOpen();
		return (StatementResult) run(List.of(select(index)), OnError.STOP, true);
	}

	private Object run(List<Pipeline.Stmt> chosen, OnError onError, boolean single) {
		Pipeline.Prepared prepared = checkOpen();
		List<org.ftn.vecdsl.vdbc.Listener> listeners = connection.listeners;
		Events.Builder start = new Events.Builder("execute.start", prepared.target).text(prepared.text);
		start.size = (long) chosen.size();
		Events.emit(listeners, start);
		DriverView driver;
		try {
			preflight(prepared, chosen, onError);
			Diagnostic unplanned = prepared.unplanned();
			if (unplanned != null) {
				throw new Errors.InternalError(unplanned.message(), List.of(unplanned), null);
			}
			driver = connection.driver;
			if (driver == null) {
				throw Errors.capability("VC005", "no executing driver for the target " + prepared.target
						+ ": this is level VDBC Core; add io.github.evolvec.vecdsl:vecdsl-driver-" + prepared.target
						+ " to the class path to execute");
			}
			if (prepared.plans == null) {
				throw Errors.internal("the program has no statement plans (SPEC 9.3)");
			}
		} catch (VdbcException error) {
			Events.emit(listeners, Core.errorFields(new Events.Builder("error", prepared.target), error));
			throw error;
		}
		cancel.set(false);
		List<ExecutionResult.Entry> entries = new ArrayList<>();
		List<StatementResult> completed = new ArrayList<>();
		for (Pipeline.Stmt statement : chosen) {
			StatementInfo info = statement.info;
			StatementResult result;
			try {
				result = runOne(prepared, driver, statement);
			} catch (VdbcException error) {
				Events.emit(listeners, Core.errorFields(new Events.Builder("error", prepared.target), error));
				if (single) {
					throw error;
				}
				if (onError == OnError.CONTINUE) {
					entries.add(new ExecutionResult.Entry(info.index(), info.label(), null, error));
					continue;
				}
				throw new VdbcException.Execution(error, info.index(), info.label(), completed);
			}
			completed.add(result);
			entries.add(new ExecutionResult.Entry(info.index(), info.label(), result, null));
			if (single) {
				return result;
			}
		}
		return new Results.Execution(entries);
	}

	private StatementResult runOne(Pipeline.Prepared prepared, DriverView driver, Pipeline.Stmt statement) {
		StatementInfo info = statement.info;
		List<org.ftn.vecdsl.vdbc.Listener> listeners = connection.listeners;
		long started = System.nanoTime();
		if (info.kind() == StatementResult.Kind.SKIPPED) {
			Results.Result result = new Results.Result(info, Results.SKIPPED_REASON, 0.0);
			Events.Builder end = Core.statementFields(new Events.Builder("statement.end", prepared.target), info)
					.codes(List.of("status.skipped"));
			end.durationMillis = 0.0;
			end.outcome = "skipped";
			Events.emit(listeners, end);
			return result;
		}
		Plan plan = prepared.plans.get(info.index());
		Map<String, Object> values = effective(statement);
		boolean nativeOn = nativeScore && driver.features().nativeScore();
		Context context = new Context(timeoutMillis, nativeOn, connection.env, cancel);
		double elapsed;
		Results.Result result;
		try {
			if (cancel.get()) {
				throw connection.error("VT002", "the execution was cancelled before the statement started",
						Diagnostic.Source.DRIVER, "vecdsl.cancelled", info, null, null, null);
			}
			RawResult raw = connection.callDriver(driver, plan, values, context, info);
			elapsed = (System.nanoTime() - started) / 1e6;
			result = Results.result(plan, statement, raw, elapsed, maxRows, nativeOn);
		} catch (VdbcException error) {
			Events.Builder end = Core.statementFields(new Events.Builder("statement.end", prepared.target), info);
			Core.errorFields(end, error);
			end.codes = List.of("status.failed", error.getCode());
			end.durationMillis = (System.nanoTime() - started) / 1e6;
			end.outcome = error.getCode().startsWith("VC") ? "refused" : "failed";
			Events.emit(listeners, end);
			throw error;
		}
		Events.Builder end = Core.statementFields(new Events.Builder("statement.end", prepared.target), info)
				.codes(List.of("status.ok"));
		end.size = Results.size(result);
		end.durationMillis = elapsed;
		end.outcome = "ok";
		Events.emit(listeners, end);
		return result;
	}

	private void preflight(Pipeline.Prepared prepared, List<Pipeline.Stmt> chosen, OnError onError) {
		Map<String, ParameterInfo> defaults = new LinkedHashMap<>();
		for (ParameterInfo p : prepared.parameters) {
			defaults.put(p.name(), p);
		}
		for (Pipeline.Stmt statement : chosen) {
			StatementInfo info = statement.info;
			if (info.kind() == StatementResult.Kind.SKIPPED) {
				continue;
			}
			String which = info.label() != null ? info.label() : String.valueOf(info.index());
			for (String name : info.parameters()) {
				ParameterInfo parameter = defaults.get(name);
				if (!bindings.containsKey(name) && !(parameter != null && parameter.hasDefault())) {
					throw bindingError("VB003",
							"$" + name + " has no value and no default; statement " + which + " reads it", name, info);
				}
			}
			for (String name : prepared.nullCompared.getOrDefault(info.index(), List.of())) {
				// A null bound to a parameter of eq, neq, in or not_in is the comparison with null that
				// check refuses (wf.cmp.nullLiteral): the same code and message, before any vendor call
				ParameterInfo parameter = defaults.get(name);
				Object value = bindings.containsKey(name) ? bindings.get(name) : parameter != null ? parameter.defaultValue() : null;
				if (value == null || (value instanceof java.util.Collection<?> items && items.stream().anyMatch(java.util.Objects::isNull))) {
					Diagnostic diagnostic = new Diagnostic(Diagnostic.Severity.ERROR, "VV000", NULL_COMPARISON_CODE,
							Diagnostic.Source.VALIDATOR, NULL_COMPARISON, info.index(), info.label(), info.construct(), null, null,
							null, null);
					throw Errors.prepare("VV000", NULL_COMPARISON, List.of(diagnostic));
				}
			}
			for (String variable : statement.env) {
				if (connection.env.apply(variable) == null) {
					throw bindingError("VB004", "the environment variable " + variable + " is not set; statement "
							+ which + " reads it", variable, info);
				}
			}
			for (Diagnostic finding : info.findings()) {
				if (refuses(finding, prepared.policy)) {
					throw Errors.capability(finding.code(),
							"statement " + which + " is refused: " + finding.message(), List.of(finding));
				}
			}
			if (onError == OnError.CONTINUE && info.kind() != StatementResult.Kind.ROWS
					&& info.kind() != StatementResult.Kind.VALUE) {
				String message = "onError continue needs a read-only program; statement " + which + " has kind "
						+ info.kind();
				Diagnostic diagnostic = new Diagnostic(Diagnostic.Severity.ERROR, "VC007", "VC007",
						Diagnostic.Source.PLANNER, message, info.index(), info.label(), null, null, null, null, null);
				throw Errors.capability("VC007", message, List.of(diagnostic));
			}
		}
	}

	@Override
	public void close() {
		closed = true;
		bindings.clear();
	}

	/** The plans of the prepared program (SPEC 9.3), or null at level Core. */
	public List<? extends org.ftn.vecdsl.vdbc.spi.StatementPlan> plans() {
		return prepared.plans == null ? null : List.copyOf(prepared.plans);
	}
}
