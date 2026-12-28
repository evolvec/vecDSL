/*
 * The Java host adapter of the VDBC TCK (vdbc-tck/ADAPTER.md). Apache-2.0.
 */
package org.ftn.vecdsl.vdbc.tck;

import java.io.BufferedReader;
import java.io.File;
import java.io.IOException;
import java.io.InputStreamReader;
import java.io.PrintStream;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.ArrayList;
import java.util.LinkedHashMap;
import java.util.LinkedHashSet;
import java.util.List;
import java.util.Locale;
import java.util.Map;
import java.util.Set;
import java.util.TreeSet;
import java.util.concurrent.CopyOnWriteArrayList;
import java.util.function.Supplier;
import java.util.regex.Matcher;
import java.util.regex.Pattern;
import java.util.stream.Stream;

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
import org.ftn.vecdsl.vdbc.ProvenanceEntry;
import org.ftn.vecdsl.vdbc.Registry;
import org.ftn.vecdsl.vdbc.ResultSet;
import org.ftn.vecdsl.vdbc.SparseVector;
import org.ftn.vecdsl.vdbc.StatementInfo;
import org.ftn.vecdsl.vdbc.StatementResult;
import org.ftn.vecdsl.vdbc.VdbcException;
import org.ftn.vecdsl.vdbc.core.ConnectionImpl;
import org.ftn.vecdsl.vdbc.core.Core;
import org.ftn.vecdsl.vdbc.core.CoreRegistry;
import org.ftn.vecdsl.vdbc.core.Errors;
import org.ftn.vecdsl.vdbc.core.Events;
import org.ftn.vecdsl.vdbc.core.Json;
import org.ftn.vecdsl.vdbc.core.PreparedImpl;
import org.ftn.vecdsl.vdbc.core.Projections;
import org.ftn.vecdsl.vdbc.core.StatementImpl;

/**
 * The Java host adapter of the VDBC TCK: it performs each case against the Java core and reports what it observed
 * (vdbc-tck/ADAPTER.md); the runner compares. Level Core and level Execute for the vendors whose Java
 * driver is on the class path (DuckDB and LanceDB, the Execute half in {@link Execute}); an Execute case of
 * a vendor without a Java driver is skipped with that reason.
 *
 * <pre>
 * python vdbc-tck/run_tck.py --host java --adapter "bash vdbc-java/tck/adapter.sh" --level core
 * python vdbc-tck/run_tck.py --host java --adapter "bash vdbc-java/tck/adapter.sh duckdb" --level execute \
 *     --target duckdb --url vecdsl:duckdb::memory:
 * </pre>
 *
 * Standard output carries the protocol only: before anything else, System.out is pointed at standard error, so that
 * nothing the in-process toolchain prints reaches the runner.
 */
public final class Adapter {

	static final int PROTOCOL = 1;
	static final String NAME = "vecdsl-java";
	/** The repository root: the working directory, or vecdsl.tck.root in a child JVM that runs elsewhere. */
	static final Path ROOT = Path.of(System.getProperty("vecdsl.tck.root", "")).toAbsolutePath();
	static final PrintStream LOG = System.err;
	/** The module cache of the run (hello's cacheDir or a fresh folder); T-SPI-1 reads generated modules there. */
	static Path cacheDir;
	/** The case folder a child JVM of Execute.performCase uses for {tmp} (the parent made it). */
	static Path forcedTmp;

	/** The log of the child JVMs of the Execute half (standard error of each), next to the adapter's own log. */
	static Path childLog() throws IOException {
		Path work = ROOT.resolve("vdbc-tck").resolve("work");
		Files.createDirectories(work);
		return work.resolve("adapter-java-children.log");
	}

	static final List<String> SELF_CHECKS = List.of("T-PREP-6", "T-GEN-1", "T-GEN-2", "T-ERR-2", "T-ERR-3", "T-HOST-1", "T-INS-1",
			"T-INS-2", "T-INS-3", "T-INS-4", "T-SEC-4");
	static final List<String> STEP_CHECKS = List.of("G3-1", "G3-2", "G3-3", "T-LVL-2", "T-VER-1", "T-REG-1",
			"T-PREP-1", "T-PREP-2", "T-PREP-3", "T-PREP-4", "T-PREP-5", "T-SEC-1", "T-BIND-1", "T-BIND-2", "T-BIND-3",
			"T-BIND-4", "T-BIND-5", "T-RS-2", "T-PROV-1", "T-PROV-2", "T-CAP-1", "T-CAP-2", "T-CAP-3");
	/** Checks this adapter does not implement (none: T-GEN-1 and T-GEN-2 are probes gen1 and gen2). */
	static final Map<String, String> NOT_YET = Map.of();
	static final Map<String, Boolean> SPEC_CODES = new LinkedHashMap<>();
	static final Pattern TARGETS_LINE = Pattern.compile("^targets\\s*\\[([^\\]]*)\\]\\s*$");

	static {
		for (String code : Errors.CODES) {
			SPEC_CODES.put(code, Errors.TRANSIENT.contains(code));
		}
	}

	/** Every VDBC error a case raised: code, API class, transient, category. */
	static final List<Object[]> RAISED = new CopyOnWriteArrayList<>();
	/** The registry, loaded on first use (a probe of T-HOST-1 loads the adapter where the core refuses to load). */
	static final class Reg {
		static final CoreRegistry R = CoreRegistry.instance();

		private Reg() {
		}
	}
	/** This JVM's class path with absolute entries, for the child JVMs (they may run in another folder). */
	static String coreClassPath = absolute(System.getProperty("java.class.path"));

	static String absolute(String classPath) {
		List<String> entries = new ArrayList<>();
		for (String entry : classPath.split(File.pathSeparator)) {
			entries.add(entry.isEmpty() ? entry : Path.of(entry).toAbsolutePath().normalize().toString());
		}
		return String.join(File.pathSeparator, entries);
	}

	private Adapter() {
	}

	static void log(String message) {
		LOG.println(message);
		LOG.flush();
	}

	// ------------------------------------------------------------------------------------------------ views

	static List<String> targetsOf(String text) {
		for (String line : text.split("\n", -1)) {
			Matcher m = TARGETS_LINE.matcher(line.strip());
			if (m.matches()) {
				List<String> out = new ArrayList<>();
				for (String t : m.group(1).split(",")) {
					if (!t.strip().isEmpty()) {
						out.add(t.strip());
					}
				}
				return out;
			}
		}
		return List.of();
	}

	/** The text with its targets line replaced by targets [ t ] (removed for null), line numbers kept. */
	static String withTargets(String text, String target) {
		List<String> lines = splitKeepEnds(text);
		String clause = target != null ? "targets [ " + target + " ]" : "";
		for (int i = 0; i < lines.size(); i++) {
			String line = lines.get(i);
			String body = stripEnd(line);
			if (TARGETS_LINE.matcher(body.strip()).matches()) {
				lines.set(i, clause + line.substring(body.length()));
				return String.join("", lines);
			}
		}
		if (target == null) {
			return text;
		}
		for (int i = 0; i < lines.size(); i++) {
			String line = lines.get(i);
			String body = stripEnd(line);
			if (body.startsWith("script ")) {
				lines.set(i, body + " " + clause + line.substring(body.length()));
				return String.join("", lines);
			}
		}
		return text;
	}

	private static List<String> splitKeepEnds(String text) {
		List<String> lines = new ArrayList<>();
		int start = 0;
		for (int i = 0; i < text.length(); i++) {
			char c = text.charAt(i);
			if (c == '\n' || (c == '\r' && (i + 1 >= text.length() || text.charAt(i + 1) != '\n'))) {
				lines.add(text.substring(start, i + 1));
				start = i + 1;
			}
		}
		if (start < text.length()) {
			lines.add(text.substring(start));
		}
		return lines;
	}

	private static String stripEnd(String line) {
		int end = line.length();
		while (end > 0 && (line.charAt(end - 1) == '\n' || line.charAt(end - 1) == '\r')) {
			end--;
		}
		return line.substring(0, end);
	}

	static String labelOf(int index, String label) {
		return label != null ? label : "#" + (index + 1);
	}

	static String lower(Enum<?> value) {
		return value == null ? null : value.name().toLowerCase(Locale.ROOT);
	}

	static Map<String, Object> statementRef(Integer index, String label) {
		if (index == null) {
			return null;
		}
		Map<String, Object> s = new LinkedHashMap<>();
		s.put("index", index);
		s.put("label", label);
		return s;
	}

	static Map<String, Object> diagnosticView(Diagnostic d) {
		Map<String, Object> v = new LinkedHashMap<>();
		v.put("severity", lower(d.severity()));
		v.put("code", d.code());
		v.put("detail", d.detail());
		v.put("source", lower(d.source()));
		v.put("message", d.message());
		v.put("statement", statementRef(d.statementIndex(), d.statementLabel()));
		v.put("construct", d.construct());
		v.put("line", d.range() != null ? d.range().line() : null);
		v.put("column", d.range() != null ? d.range().column() : null);
		return v;
	}

	static Map<String, Object> raisedView(Throwable error) {
		Map<String, Object> v = new LinkedHashMap<>();
		if (error instanceof VdbcException e) {
			VdbcException recorded = e instanceof VdbcException.Execution && e.getCause() instanceof VdbcException c ? c
					: e;
			RAISED.add(new Object[] {recorded.getCode(), Errors.apiClass(recorded), recorded.isTransient(),
					lower(recorded.getCategory())});
			Diagnostic first = e.getDiagnostics().isEmpty() ? null : e.getDiagnostics().get(0);
			v.put("code", e.getCode());
			v.put("category", lower(e.getCategory()));
			v.put("message", e.getMessage());
			v.put("transient", e.isTransient());
			v.put("statement", first != null ? statementRef(first.statementIndex(), first.statementLabel()) : null);
			v.put("parameter", e instanceof Errors.BindingError b ? b.parameter() : null);
			List<Object> diagnostics = new ArrayList<>();
			for (Diagnostic d : e.getDiagnostics()) {
				diagnostics.add(diagnosticView(d));
			}
			v.put("diagnostics", diagnostics);
			v.put("class", specClass(Errors.apiClass(e)));
			if (e instanceof VdbcException.Execution x) {
				v.put("failedIndex", x.getFailedIndex());
				v.put("failedLabel", x.getFailedLabel());
				List<Object> completed = new ArrayList<>();
				for (StatementResult r : x.getCompleted()) {
					completed.add(labelOf(r.index(), r.label()));
				}
				v.put("completed", completed);
			}
			Throwable cause = e.getCause();
			if (cause != null) {
				Map<String, Object> c = new LinkedHashMap<>();
				c.put("type", cause.getClass().getName());
				c.put("message", String.valueOf(cause.getMessage()));
				v.put("cause", c);
			}
			if (first != null && first.vendor() != null) {
				Map<String, Object> vendor = new LinkedHashMap<>();
				vendor.put("code", first.vendor().code());
				vendor.put("message", first.vendor().message());
				vendor.put("exceptionType", first.vendor().exceptionType());
				v.put("vendor", vendor);
			}
			return v;
		}
		v.put("code", null);
		v.put("category", null);
		v.put("message", error.getClass().getSimpleName() + ": " + error.getMessage());
		v.put("transient", null);
		v.put("statement", null);
		v.put("parameter", null);
		v.put("diagnostics", List.of());
		List<Object> trace = new ArrayList<>();
		for (StackTraceElement element : error.getStackTrace()) {
			if (trace.size() < 3) {
				trace.add(element.toString());
			}
		}
		v.put("traceback", trace);
		return v;
	}

	/**
	 * The class name of SPEC 8.3 for a Java exception class of SPEC 11 (VdbcException.Execution is ExecutionError):
	 * the kit's expectations name SPEC 8.3's classes (tcklib/execute.py, T-EXEC-3), the Java rendering nests them in
	 * VdbcException. T-ERR-2 keeps the Java names.
	 */
	static String specClass(String javaClass) {
		return switch (javaClass) {
		case "Prepare", "Capability", "Binding", "Vendor", "Connection", "Timeout", "State", "Internal", "Execution" ->
			javaClass + "Error";
		default -> javaClass;
		};
	}

	/** The class path without the Java drivers (a Core probe must see no driver, T-INS-4). */
	static String withoutDrivers() {
		List<String> kept = new ArrayList<>();
		for (String entry : coreClassPath.split(File.pathSeparator)) {
			if (!Path.of(entry).getFileName().toString().matches("vecdsl-driver-[a-z]+-\\d.*")) {
				kept.add(entry);
			}
		}
		return String.join(File.pathSeparator, kept);
	}

	static List<Object> constructsView(List<Object[]> entries) {
		List<Object> out = new ArrayList<>();
		for (Object[] e : entries) {
			out.add(Boolean.TRUE.equals(e[2]) ? List.of(e[0], e[1], "pending") : List.of(e[0], e[1]));
		}
		return out;
	}

	static Map<String, Object> provenanceView(PreparedImpl prepared, StatementInfo statement) {
		List<Object[]> entries = new ArrayList<>();
		List<Boolean> pending = prepared.generationPending(statement.index());
		Set<String> sha = new TreeSet<>();
		for (int i = 0; i < statement.provenance().size(); i++) {
			ProvenanceEntry e = statement.provenance().get(i);
			entries.add(new Object[] {e.construct(), Projections.status(e.status()), pending.get(i)});
			sha.add(e.coverage().indexSha256());
		}
		Map<String, Object> v = new LinkedHashMap<>();
		v.put("label", labelOf(statement.index(), statement.label()));
		v.put("statement", statement.construct());
		v.put("constructs", constructsView(entries));
		v.put("sha256", new ArrayList<>(sha));
		return v;
	}

	static Map<String, Object> reportView(Capabilities.ProgramReport report) {
		List<Object> statements = new ArrayList<>();
		for (Capabilities.StatementReport s : report.statements()) {
			List<Object[]> entries = new ArrayList<>();
			Object[][] buckets = {{s.nativeRows(), false}, {s.concealed(), false}, {s.unsupported(), false},
					{s.pending(), true}, {s.notApplicable(), false}};
			for (Object[] bucket : buckets) {
				@SuppressWarnings("unchecked")
				List<CoverageRow> rows = (List<CoverageRow>) bucket[0];
				// a row in the concealed list is concealed for this statement even when the row itself is native: a
				// written search parameter the target does not apply conceals it for the statement
				boolean concealed = bucket[0] == s.concealed();
				for (CoverageRow row : rows) {
					entries.add(new Object[] {row.construct(),
							concealed ? Projections.status(CoverageRow.Status.CONCEALED) : Projections.status(row.status()),
							bucket[1]});
				}
			}
			Map<String, Object> v = new LinkedHashMap<>();
			v.put("label", labelOf(s.index(), s.label()));
			v.put("statement", s.construct());
			v.put("constructs", constructsView(entries));
			v.put("runnable", s.runnable());
			statements.add(v);
		}
		Map<String, Object> v = new LinkedHashMap<>();
		v.put("runnable", report.runnable());
		v.put("statements", statements);
		return v;
	}

	static List<Object> scoreView(PreparedImpl prepared) {
		List<Object> found = new ArrayList<>();
		for (StatementInfo statement : prepared.statements()) {
			ResultSet.ScoreInfo info = prepared.scoreInfo(statement.index());
			if (info == null) {
				continue;
			}
			Map<String, Object> score = new LinkedHashMap<>();
			score.put("form", info.form());
			score.put("higherIsBetter", info.higherIsBetter());
			List<Object> range = null;
			if (info.bounded()) {
				range = new ArrayList<>();
				range.add(info.rangeMin());
				range.add(info.rangeMax());
			}
			score.put("range", range);
			Map<String, Object> v = new LinkedHashMap<>();
			v.put("index", statement.index());
			v.put("label", statement.label());
			v.put("score", score);
			v.put("metric", info.metric());
			found.add(v);
		}
		return found;
	}

	static Map<String, Object> preparedViews(PreparedImpl prepared, List<String> observe) {
		Map<String, Object> views = new LinkedHashMap<>();
		List<Object> diagnostics = new ArrayList<>();
		for (Diagnostic d : prepared.diagnostics()) {
			diagnostics.add(diagnosticView(d));
		}
		views.put("diagnostics", diagnostics);
		if (observe.contains("irHash")) {
			views.put("irHash", prepared.irHash());
		}
		if (observe.contains("provenance")) {
			List<Object> list = new ArrayList<>();
			for (StatementInfo s : prepared.statements()) {
				list.add(provenanceView(prepared, s));
			}
			views.put("provenance", list);
		}
		if (observe.contains("parameters")) {
			List<Object> list = new ArrayList<>();
			for (ParameterInfo p : prepared.parameters()) {
				Map<String, Object> v = new LinkedHashMap<>();
				v.put("name", p.name());
				v.put("type", lower(p.type()));
				v.put("hasDefault", p.hasDefault());
				v.put("default", p.defaultValue());
				list.add(v);
			}
			views.put("parameters", list);
		}
		if (observe.contains("statements")) {
			List<Object> list = new ArrayList<>();
			for (StatementInfo s : prepared.statements()) {
				Map<String, Object> v = new LinkedHashMap<>();
				v.put("index", s.index());
				v.put("label", labelOf(s.index(), s.label()));
				v.put("construct", s.construct());
				v.put("kind", s.kind().name());
				v.put("parameters", new ArrayList<>(s.parameters()));
				list.add(v);
			}
			views.put("statements", list);
		}
		if (observe.contains("scoreInfo")) {
			views.put("scoreInfo", scoreView(prepared));
		}
		return views;
	}

	static Map<String, Object> capabilitiesView(Capabilities caps, List<String> observe) {
		Map<String, Object> views = new LinkedHashMap<>();
		Map<String, Object> c = new LinkedHashMap<>();
		c.put("vendor", caps.target());
		c.put("features", caps.features().isPresent() ? "declared" : null);
		views.put("capabilities", c);
		Capabilities.CoverageSummary summary = caps.coverage();
		if (observe.contains("rows")) {
			List<Object> rows = new ArrayList<>();
			for (CoverageRow r : caps.rows(null, null)) {
				Map<String, Object> v = new LinkedHashMap<>();
				v.put("construct", r.construct());
				v.put("status", Projections.status(r.status()));
				v.put("pending", lower(r.pending()));
				v.put("reason", r.reason());
				rows.add(v);
			}
			views.put("rows", rows);
		}
		if (observe.contains("coverage")) {
			Map<String, Object> counts = new LinkedHashMap<>();
			summary.byStatus().forEach((status, count) -> counts.put(Projections.status(status), count));
			counts.put("pending", summary.pending());
			Map<String, Object> v = new LinkedHashMap<>();
			v.put("vendor", summary.vendor());
			v.put("source", summary.source());
			v.put("sha256", summary.sha256());
			v.put("rows", summary.rows());
			v.put("counts", counts);
			views.put("coverage", v);
		}
		return views;
	}

	/** A JSON value of a case converted to the host type of the parameter (ADAPTER.md, "Values"; SPEC 6.4). */
	static Object toHost(Object value, String kind) {
		if (value instanceof Map<?, ?> map && map.size() == 1 && "non-json".equals(map.get("$host"))) {
			return new Object();
		}
		if (kind == null) {
			return value;
		}
		switch (kind) {
		case "vector":
			if (value instanceof List<?> list && list.stream().allMatch(v -> v instanceof Number)) {
				float[] out = new float[list.size()];
				for (int i = 0; i < out.length; i++) {
					out[i] = ((Number) list.get(i)).floatValue();
				}
				return out;
			}
			return value;
		case "sparse_vector":
			if (value instanceof Map<?, ?> map && map.keySet().equals(Set.of("indices", "values"))
					&& map.get("indices") instanceof List<?> indices && map.get("values") instanceof List<?> values) {
				int[] i = new int[indices.size()];
				float[] v = new float[values.size()];
				for (int k = 0; k < i.length; k++) {
					i[k] = ((Number) indices.get(k)).intValue();
				}
				for (int k = 0; k < v.length; k++) {
					v[k] = ((Number) values.get(k)).floatValue();
				}
				return new SparseVector(i, v);
			}
			return value;
		case "multi_vector":
			if (value instanceof List<?> rows && rows.stream().allMatch(
					r -> r instanceof List<?> row && row.stream().allMatch(x -> x instanceof Number))) {
				float[][] out = new float[rows.size()][];
				for (int r = 0; r < out.length; r++) {
					out[r] = (float[]) toHost(rows.get(r), "vector");
				}
				return out;
			}
			return value;
		default:
			return value;
		}
	}

	/** A bound host value as JSON (float[] as a list, SparseVector as {indices, values}). */
	static Object toJson(Object value) {
		if (value instanceof SparseVector s) {
			Map<String, Object> v = new LinkedHashMap<>();
			List<Object> indices = new ArrayList<>();
			for (int i : s.indices()) {
				indices.add(i);
			}
			List<Object> values = new ArrayList<>();
			for (float f : s.values()) {
				values.add(f);
			}
			v.put("indices", indices);
			v.put("values", values);
			return v;
		}
		if (value instanceof float[] f) {
			List<Object> out = new ArrayList<>();
			for (float x : f) {
				out.add(x);
			}
			return out;
		}
		if (value instanceof float[][] rows) {
			List<Object> out = new ArrayList<>();
			for (float[] row : rows) {
				out.add(toJson(row));
			}
			return out;
		}
		return value;
	}

	// ------------------------------------------------------------------------------------------------ the steps

	/** The connection, the prepared program and the case's program. */
	static final class Session {
		final Map<String, Object> inputs;
		Connection connection;
		PreparedImpl prepared;

		Session(Map<String, Object> inputs) {
			this.inputs = inputs;
		}

		String programText() throws IOException {
			Object program = inputs.get("program");
			if (!(program instanceof Map<?, ?> p)) {
				return null;
			}
			if (p.containsKey("text")) {
				return String.valueOf(p.get("text"));
			}
			return Files.readString(ROOT.resolve(String.valueOf(p.get("path"))), StandardCharsets.UTF_8);
		}

		String target() throws IOException {
			Object target = inputs.get("target");
			if (target instanceof String s && !s.isEmpty()) {
				return s;
			}
			String text = programText();
			List<String> listed = targetsOf(text == null ? "" : text);
			return listed.isEmpty() ? "duckdb" : listed.get(0);
		}

		Path tmp;
		boolean ownTmp;

		/** {tmp}: the case's fresh folder (ADAPTER.md, "Results cases"). */
		Path tmp() throws IOException {
			if (tmp == null) {
				if (forcedTmp != null) {
					tmp = forcedTmp;
				} else {
					tmp = Files.createTempDirectory("vdbc-tck-case-");
					ownTmp = true;
				}
			}
			return tmp;
		}

		/** {tmp}: the case's fresh folder; {connection}: the case's connection URL (ADAPTER.md). */
		String expand(String url) throws IOException {
			String out = url;
			if (out.contains("{connection}")) {
				Object connection = inputs.get("connection");
				out = out.replace("{connection}", connection == null ? "" : String.valueOf(connection));
			}
			if (out.contains("{tmp}")) {
				out = out.replace("{tmp}", tmp().toString().replace('\\', '/'));
			}
			return out;
		}

		Connection connect() throws IOException {
			if (connection == null) {
				Object url = inputs.get("connection");
				if (url == null || "core".equals(url)) {
					connection = Reg.R.coreConnection(target(), null);
				} else {
					String expanded = expand(String.valueOf(url));
					connection = Reg.R.connect(expanded, Servers.options(expanded), System::getenv);
				}
			}
			return connection;
		}

		void close() {
			if (connection != null) {
				try {
					connection.close();
				} catch (RuntimeException e) {
					log("close failed: " + e);
				}
			}
			if (ownTmp && tmp != null) {
				deleteTree(tmp);
			}
		}
	}

	static Map<String, Object> resultView(StatementResult result) {
		Map<String, Object> v = new LinkedHashMap<>();
		v.put("index", result.index());
		v.put("label", result.label());
		v.put("construct", result.construct());
		v.put("kind", result.kind().name());
		switch (result.kind()) {
		case ROWS -> {
			List<Hit> hits = new ArrayList<>();
			result.rows().forEach(hits::add);
			List<Object> rows = new ArrayList<>();
			for (Hit h : hits) {
				Map<String, Object> row = new LinkedHashMap<>();
				row.put("key", h.key());
				row.put("score", h.score());
				row.put("fields", h.fields());
				rows.add(row);
			}
			v.put("rows", rows);
			v.put("keyField", hits.isEmpty() ? null : hits.get(0).keyField());
		}
		case COUNT -> {
			v.put("count", result.count());
			v.put("counts", result.counts());
			if (!result.generatedKeys().isEmpty()) {
				v.put("generatedKeys", result.generatedKeys());
			}
		}
		case VALUE -> v.put("value", result.value());
		case DONE -> v.put("applied", result.applied().orElse(null));
		case BATCH -> {
			List<Object> items = new ArrayList<>();
			for (StatementResult item : result.items()) {
				items.add(resultView(item));
			}
			v.put("results", items);
		}
		default -> v.put("reason", result.skippedReason());
		}
		List<Object[]> entries = new ArrayList<>();
		for (ProvenanceEntry e : result.provenance()) {
			entries.add(new Object[] {e.construct(), Projections.status(e.status()), false});
		}
		v.put("provenance", constructsView(entries));
		return v;
	}

	@SuppressWarnings("unchecked")
	static Map<String, Object> perform(Map<String, Object> message) {
		Map<String, Object> inputs = (Map<String, Object>) message.get("inputs");
		List<String> observe = new ArrayList<>();
		for (Object o : (List<Object>) message.getOrDefault("observe", List.of())) {
			observe.add(String.valueOf(o));
		}
		Session session = new Session(inputs);
		List<Object> steps = new ArrayList<>();
		Map<String, Object> observed = new LinkedHashMap<>();
		observed.put("steps", steps);
		try {
			for (Object item : (List<Object>) inputs.getOrDefault("steps", List.of())) {
				Map<String, Object> step = (Map<String, Object>) item;
				String op = String.valueOf(step.get("op"));
				Map<String, Object> entry = new LinkedHashMap<>();
				entry.put("op", op);
				entry.put("ok", false);
				entry.put("raised", null);
				steps.add(entry);
				try {
					switch (op) {
					case "connect" -> {
						if (session.connection != null) {
							session.connection.close();
						}
						Map<String, Object> options = step.get("options") instanceof Map<?, ?> m
								? (Map<String, Object>) m : Map.of();
						session.connection = Reg.R.connect(session.expand(String.valueOf(step.get("url"))), options,
								System::getenv);
					}
					case "prepare", "prepareIr" -> {
						Map<String, Object> options = step.get("options") instanceof Map<?, ?> m
								? (Map<String, Object>) m : Map.of();
						Connection.ConcealedPolicy concealed = Connection.ConcealedPolicy
								.valueOf(String.valueOf(options.getOrDefault("concealed", "allow")).toUpperCase(Locale.ROOT));
						boolean nativeScore = Boolean.TRUE.equals(options.get("nativeScore"));
						Connection connection = session.connect();
						Connection.PrepareOptions prepareOptions = new Connection.PrepareOptions(concealed, nativeScore);
						if (op.equals("prepare")) {
							String text = session.programText();
							if (step.containsKey("targets")) {
								Object targets = step.get("targets");
								text = withTargets(text == null ? "" : text, targets == null ? null : String.valueOf(targets));
							}
							session.prepared = (PreparedImpl) connection.prepare(text, prepareOptions);
						} else {
							Map<String, Object> document = Json.parseObject(Files.readString(
									ROOT.resolve(String.valueOf(step.get("ir"))), StandardCharsets.UTF_8));
							session.prepared = (PreparedImpl) connection.prepareIr(document, prepareOptions);
						}
						entry.putAll(preparedViews(session.prepared, observe));
					}
					case "bind" -> {
						Map<String, String> kinds = new LinkedHashMap<>();
						for (ParameterInfo p : session.prepared.parameters()) {
							kinds.put(p.name(), lower(p.type()));
						}
						String name = String.valueOf(step.get("name"));
						((PreparedStatement) session.prepared).bind(name, toHost(step.get("value"), kinds.get(name)));
					}
					case "bindings" -> {
						Map<String, Object> values = ((StatementImpl) session.prepared)
								.effectiveBindings(String.valueOf(step.get("statement")));
						Map<String, Object> json = new LinkedHashMap<>();
						values.forEach((k, v) -> json.put(k, toJson(v)));
						entry.put("bindings", json);
					}
					case "execute" -> {
						Map<String, Object> options = step.get("options") instanceof Map<?, ?> m
								? (Map<String, Object>) m : Map.of();
						PreparedStatement statement = (PreparedStatement) session.prepared;
						if (options.get("timeoutMs") instanceof Number n) {
							statement.setTimeout(n.longValue());
						}
						Object executed;
						if (step.get("statement") != null) {
							executed = statement.execute(String.valueOf(step.get("statement")));
						} else {
							PreparedStatement.OnError onError = PreparedStatement.OnError.valueOf(
									String.valueOf(options.getOrDefault("onError", "stop")).toUpperCase(Locale.ROOT));
							executed = statement.execute(new PreparedStatement.ExecuteOptions(onError));
						}
						if (observe.contains("results") || observe.contains("execution")) {
							Map<String, Object> view = new LinkedHashMap<>();
							List<Object> statements = new ArrayList<>();
							List<Object> errors = new ArrayList<>();
							if (executed instanceof ExecutionResult result) {
								for (StatementResult r : result.results()) {
									statements.add(resultView(r));
								}
								for (ExecutionResult.Entry e : result.entries()) {
									if (e.failed()) {
										errors.add(Map.of("index", e.index(), "label", String.valueOf(e.label()),
												"code", e.error().getCode()));
									}
								}
							} else {
								statements.add(resultView((StatementResult) executed));
							}
							view.put("statements", statements);
							view.put("errors", errors);
							observed.put("results", view);
							entry.put("results", view);
						}
					}
					case "rollback" -> session.connect().rollback();
					case "commit" -> session.connect().commit();
					case "check" -> {
						Capabilities.ProgramReport report = Reg.R.capabilities(session.target())
								.check(session.programText() == null ? "" : session.programText());
						entry.put("report", reportView(report));
					}
					case "capabilities" -> entry.putAll(capabilitiesView(Reg.R.capabilities(session.target()),
							observe));
					case "fixture" -> {
						// the files are in place and this JVM runs in the fixture's folder (Execute.performCase)
						if (!Execute.child) {
							throw new IllegalStateException("a fixture step runs in a child JVM in the case's folder");
						}
					}
					default -> throw new IllegalArgumentException("unknown step " + op);
					}
					entry.put("ok", true);
				} catch (RuntimeException | IOException | LinkageError error) {
					entry.put("raised", raisedView(error));
					if (op.equals("prepare") || op.equals("prepareIr")) {
						entry.put("diagnostics", List.of());
					}
					if (op.equals("execute") && error instanceof VdbcException.Execution x) {
						List<Object> completed = new ArrayList<>();
						for (StatementResult r : x.getCompleted()) {
							completed.add(resultView(r));
						}
						Map<String, Object> failure = new LinkedHashMap<>();
						failure.put("index", x.getFailedIndex());
						failure.put("label", x.getFailedLabel());
						failure.put("code", x.getCode());
						observed.put("results", Map.of("statements", completed, "errors", List.of(failure)));
					}
					break;
				}
			}
		} finally {
			session.close();
		}
		return observed;
	}

	// ------------------------------------------------------------------------------------------------ self checks

	static List<Path> samples() throws IOException {
		try (Stream<Path> list = Files.list(ROOT.resolve("spec/conformance"))) {
			return list.filter(p -> Files.isRegularFile(p.resolve("ir.json"))
					&& Files.isRegularFile(p.resolve("program.vecDSL"))).sorted().toList();
		}
	}

	static String read(Path path) throws IOException {
		return Files.readString(path, StandardCharsets.UTF_8);
	}

	static String text(String sample) throws IOException {
		return read(ROOT.resolve("spec/conformance").resolve(sample).resolve("program.vecDSL"));
	}

	static String tck(String name) throws IOException {
		return read(ROOT.resolve("vdbc-tck/programs").resolve(name));
	}

	static final String LITERAL = "(\"(?:[^\"\\\\]|\\\\.)*\"|'(?:[^'\\\\]|\\\\.)*')";
	static final Pattern REFUSAL = Pattern.compile(
			"\\bthrow\\s+(?:[A-Za-z_$][\\w$]*\\.)*unsupported\\(\\s*" + LITERAL + "\\s*,\\s*" + LITERAL + "\\s*\\)");

	/**
	 * T-PREP-6: every refusal call the generators wrote into the generated Java program files of every sample, for
	 * every target, is a VC003 finding of the core, and executing its statement is refused before any vendor call.
	 */
	@SuppressWarnings("unchecked")
	static String[] checkPrep6() throws IOException {
		List<String> targets = org.ftn.vecdsl.vdbc.core.CoverageIndex.vendors();
		int calls = 0;
		int findings = 0;
		int refused = 0;
		int skipped = 0;
		int programs = 0;
		List<String> problems = new ArrayList<>();
		List<String> unplanned = new ArrayList<>();
		List<Path> samples = samples();
		for (Path sample : samples) {
			String text = read(sample.resolve("program.vecDSL"));
			for (String target : targets) {
				String programText = withTargets(text, target.equals("duckdb") ? null : target);
				try (ConnectionImpl connection = Reg.R.coreConnection(target, name -> "set")) {
					PreparedImpl prepared;
					try {
						prepared = (PreparedImpl) connection.prepare(programText);
					} catch (VdbcException error) {
						problems.add(sample.getFileName() + "@" + target + ": prepare raised " + error.getCode());
						continue;
					}
					programs++;
					Map<String, Object> manifest = prepared.moduleManifest();
					if (manifest == null) {
						unplanned.add(sample.getFileName() + "@" + target);
						continue;
					}
					int inFiles = 0;
					for (Object item : (List<Object>) manifest.get("files")) {
						String path = String.valueOf(((Map<String, Object>) item).get("path"));
						String name = path.substring(path.lastIndexOf('/') + 1);
						if (!name.endsWith(".java") || name.endsWith("Runtime.java")) {
							continue;
						}
						Matcher m = REFUSAL.matcher(read(prepared.moduleFolder().resolve(path)));
						while (m.find()) {
							inFiles++;
						}
					}
					List<Diagnostic> found = prepared.diagnostics().stream().filter(d -> "VC003".equals(d.code()))
							.toList();
					calls += inFiles;
					findings += found.size();
					if (inFiles != found.size()) {
						problems.add(sample.getFileName() + "@" + target + ": " + inFiles + " refusal calls, "
								+ found.size() + " VC003 findings");
					}
					Set<Integer> statements = new LinkedHashSet<>();
					for (Diagnostic d : found) {
						statements.add(d.statementIndex());
					}
					for (Integer index : statements) {
						if (index == null) {
							problems.add(sample.getFileName() + "@" + target + ": a VC003 finding names no statement");
							continue;
						}
						StatementInfo info = prepared.statement(index);
						Diagnostic first = info.findings().stream()
								.filter(d -> Set.of("VC001", "VC002", "VC003").contains(d.code())).findFirst()
								.orElseThrow();
						try {
							((PreparedStatement) prepared).execute(index);
							problems.add(sample.getFileName() + "@" + target + " " + info.label()
									+ ": execute did not raise");
						} catch (VdbcException error) {
							if (info.kind() == StatementResult.Kind.SKIPPED) {
								skipped++;
								if (!error.getCode().equals("VC005")) {
									problems.add(sample.getFileName() + "@" + target + " " + info.label()
											+ ": a connection statement raised " + error.getCode());
								}
							} else if (!error.getCode().equals(first.code())) {
								problems.add(sample.getFileName() + "@" + target + " " + info.label()
										+ ": execute raised " + error.getCode() + ", expected " + first.code());
							} else {
								refused++;
							}
						}
					}
				}
			}
		}
		String reason = programs + " programs prepared of " + samples.size() * targets.size()
				+ " (samples x targets): " + calls + " refusal calls in the generated Java program files, " + findings
				+ " VC003 findings at prepare; " + refused + " statements refused in the pre-flight check, " + skipped
				+ " connection statements (never executed, no vendor call)";
		if (!unplanned.isEmpty()) {
			reason += "; " + unplanned.size() + " programs have no generated module because the toolchain's generator "
					+ "failed (a VI000 finding at prepare, execution refused): " + String.join(", ", unplanned);
		}
		if (!problems.isEmpty()) {
			return new String[] {"fail", reason + "; problems: " + String.join("; ",
					problems.subList(0, Math.min(5, problems.size())))};
		}
		return new String[] {"pass", reason};
	}

	interface Action {
		void run() throws Exception;
	}

	/** Run a Java class's main in a fresh JVM (a host process of its own) and read the JSON it prints last. */
	static Map<String, Object> child(String classPath, List<String> jvm, List<String> args, Map<String, String> env,
			Path cwd) throws IOException, InterruptedException {
		List<String> command = new ArrayList<>();
		command.add(Path.of(System.getProperty("java.home"), "bin", "java").toString());
		command.addAll(jvm);
		command.add("-cp");
		command.add(classPath);
		command.add(Adapter.class.getName());
		command.addAll(args);
		ProcessBuilder builder = new ProcessBuilder(command).directory((cwd != null ? cwd : ROOT).toFile());
		builder.environment().putAll(env);
		builder.environment().remove("VECDSL_EVENTS");
		if (env.containsKey("VECDSL_EVENTS")) {
			builder.environment().put("VECDSL_EVENTS", env.get("VECDSL_EVENTS"));
		}
		builder.redirectError(ProcessBuilder.Redirect.DISCARD);
		Process process = builder.start();
		String out = new String(process.getInputStream().readAllBytes(), StandardCharsets.UTF_8);
		int status = process.waitFor();
		List<String> lines = out.lines().filter(l -> !l.isBlank()).toList();
		if (lines.isEmpty()) {
			throw new IOException("child JVM printed nothing (status " + status + ")");
		}
		Map<String, Object> value = Json.parseObject(lines.get(lines.size() - 1));
		value.put("status", (long) status);
		return value;
	}

	/** The class path without the toolchain jar: the core and the adapter only. */
	static String withoutToolchain() {
		List<String> kept = new ArrayList<>();
		for (String entry : coreClassPath.split(File.pathSeparator)) {
			if (!entry.contains("vecdsl-cli")) {
				kept.add(entry);
			}
		}
		return String.join(File.pathSeparator, kept);
	}

	static String[] checkErr2() throws Exception {
		Map<String, String> expectedClass = new LinkedHashMap<>();
		expectedClass.put("VP", "Prepare");
		expectedClass.put("VV", "Prepare");
		expectedClass.put("VC004", "Prepare");
		expectedClass.put("VC", "Capability");
		expectedClass.put("VB", "Binding");
		expectedClass.put("VN", "Connection");
		expectedClass.put("VS", "State");
		expectedClass.put("VI", "Internal");
		expectedClass.put("VE", "Vendor");
		expectedClass.put("VT", "Timeout");
		Map<String, String> categories = Map.of("VP", "parse", "VV", "validation", "VC", "capability", "VB", "binding",
				"VN", "connection", "VS", "state", "VI", "internal", "VE", "vendor", "VT", "timeout");
		Map<String, VdbcException> provoked = new LinkedHashMap<>();
		Map<String, Action> attempts = new LinkedHashMap<>();
		ConnectionImpl duck = Reg.R.coreConnection("duckdb", null);
		attempts.put("VP000", () -> duck.prepare("script broken\nx: drop\n"));  // vecdsl-lint: ignore (broken on purpose)
		attempts.put("VV000", () -> duck.prepare(text("wf_recall_one")));
		attempts.put("VV001", () -> duck.prepare(text("linking_unknown_field")));
		attempts.put("VV002", () -> duck.prepareIr(Json.parseObject(tck("T-VER-1/ir-2.0.json")),
				Connection.PrepareOptions.DEFAULT));
		attempts.put("VC004", () -> Reg.R.coreConnection("milvus", null).prepare(tck("T-PREP-1/program.vecDSL")));
		attempts.put("VC005", () -> Reg.R.connect("vecdsl:novendor:x", Map.of(), System::getenv));
		attempts.put("VC005 execute", () -> duck.prepare(text("duckdb_demo")).execute("createProducts"));
		attempts.put("VC002", () -> Reg.R.coreConnection("qdrant", null).prepare(tck("T-PREP-4/program.vecDSL"))
				.execute("grouped"));
		attempts.put("VC006", () -> duck.prepare(tck("T-PREP-5/program.vecDSL"),
				new Connection.PrepareOptions(Connection.ConcealedPolicy.DENY, false)).execute("similar"));
		attempts.put("VC007 rollback", duck::rollback);
		attempts.put("VC007 continue", () -> duck.prepare(text("duckdb_demo"))
				.execute(new PreparedStatement.ExecuteOptions(PreparedStatement.OnError.CONTINUE)));
		attempts.put("VC007 native score", () -> duck.prepare(text("duckdb_demo"),
				new Connection.PrepareOptions(Connection.ConcealedPolicy.ALLOW, true)));
		attempts.put("VB001", () -> duck.prepare(tck("T-BIND-1/program.vecDSL")).bind("nope", 1L));
		attempts.put("VB002", () -> duck.prepare(tck("T-BIND-2/program.vecDSL")).bind("n", 1.5));
		attempts.put("VB003", () -> duck.prepare(tck("T-BIND-3/program.vecDSL")).execute("similar"));
		attempts.put("VB005", () -> duck.prepare(tck("T-BIND-4/program.vecDSL")).bind("queryVector", new float[] {0.1f}));
		attempts.put("VN000", () -> Reg.R.connect("not-a-url", Map.of(), System::getenv));
		attempts.put("VN002", () -> Reg.R.connect("vecdsl:qdrant:http://localhost:6333", Map.of("apiKey", "secret"),
				System::getenv));
		attempts.put("VN002 url", () -> Reg.R.connect("vecdsl:qdrant:http://user:secret@localhost:6333", Map.of(),
				System::getenv));
		ConnectionImpl closed = Reg.R.coreConnection("duckdb", null);
		closed.close();
		attempts.put("VS000", () -> closed.prepare(text("duckdb_demo")));
		Object[] refusal = null;
		outer: for (Path sample : samples()) {
			for (String target : List.of("qdrant", "redis", "pinecone")) {
				PreparedStatement prepared = Reg.R.coreConnection(target, null)
						.prepare(withTargets(read(sample.resolve("program.vecDSL")), target));
				for (StatementInfo statement : prepared.statements()) {
					List<String> codes = statement.findings().stream().map(Diagnostic::code)
							.filter(c -> Set.of("VC001", "VC002", "VC003").contains(c)).toList();
					if (!codes.isEmpty() && codes.get(0).equals("VC003")
							&& statement.kind() != StatementResult.Kind.SKIPPED) {
						refusal = new Object[] {prepared, statement.index()};
						break outer;
					}
				}
			}
		}
		if (refusal != null) {
			Object[] found = refusal;
			attempts.put("VC003", () -> ((PreparedStatement) found[0]).execute((int) found[1]));
		}
		for (Map.Entry<String, Action> attempt : attempts.entrySet()) {
			try {
				attempt.getValue().run();
				provoked.put(attempt.getKey(), null);
			} catch (VdbcException error) {
				provoked.put(attempt.getKey(), error);
			}
		}
		Map<String, Object> internal = child(withoutToolchain(), List.of(), List.of("--probe", "missing-toolchain"),
				Map.of(), null);
		List<String> problems = new ArrayList<>();
		List<Object[]> seen = new ArrayList<>();
		for (Map.Entry<String, VdbcException> entry : provoked.entrySet()) {
			VdbcException error = entry.getValue();
			if (error == null) {
				problems.add(entry.getKey() + ": nothing raised");
				continue;
			}
			seen.add(new Object[] {error.getCode(), Errors.apiClass(error), error.isTransient(),
					lower(error.getCategory())});
			if (!entry.getKey().startsWith(error.getCode())) {
				problems.add(entry.getKey() + ": raised " + error.getCode());
			}
			if (error.getDiagnostics().isEmpty() || error.getDiagnostics().get(0).detail() == null) {
				problems.add(entry.getKey() + ": no diagnostic with a detail (SPEC 8.1)");
			}
		}
		if (!"VI000".equals(internal.get("code"))) {
			problems.add("missing toolchain: raised " + internal.get("code"));
		} else {
			seen.add(new Object[] {internal.get("code"), internal.get("class"), internal.get("transient"),
					internal.get("category")});
		}
		List<Object[]> all = new ArrayList<>(seen);
		all.addAll(RAISED);
		Set<String> codes = new TreeSet<>();
		for (Object[] item : all) {
			String code = String.valueOf(item[0]);
			codes.add(code);
			if (!SPEC_CODES.containsKey(code)) {
				problems.add(code + " is not a code of SPEC 8.2");
				continue;
			}
			if (!SPEC_CODES.get(code).equals(item[2])) {
				problems.add(code + " has transient " + item[2]);
			}
			String want = expectedClass.containsKey(code) ? expectedClass.get(code)
					: expectedClass.get(code.substring(0, 2));
			if (want != null && !want.equals(item[1])) {
				problems.add(code + " raised as " + item[1] + ", expected " + want);
			}
			if (!String.valueOf(item[3]).equals(categories.get(code.substring(0, 2)))) {
				problems.add(code + " has category " + item[3]);
			}
		}
		for (String name : List.of("Prepare", "Capability", "Binding", "Vendor", "Connection", "Timeout", "State",
				"Internal", "Execution")) {
			Class<?> type = Class.forName(VdbcException.class.getName() + "$" + name);
			if (!VdbcException.class.isAssignableFrom(type) || !RuntimeException.class.isAssignableFrom(type)) {
				problems.add(name + " is not an unchecked VdbcException");
			}
		}
		if (refusal == null) {
			problems.add("no statement with a VC003 finding was found to execute");
		}
		String reason = (provoked.size() + 1) + " errors provoked and " + RAISED.size() + " raised by earlier cases; codes "
				+ String.join(", ", codes) + "; each in SPEC 8.2 with its transient flag, category and class of "
				+ "SPEC 11 (VdbcException extends RuntimeException; Prepare, Capability, Binding, Vendor, Connection, "
				+ "Timeout, State, Internal, Execution); every error carries a diagnostic with detail";
		return problems.isEmpty() ? new String[] {"pass", reason}
				: new String[] {"fail", reason + "; problems: "
						+ String.join("; ", problems.subList(0, Math.min(6, problems.size())))};
	}

	@SuppressWarnings("unchecked")
	static String[] checkErr3() throws IOException {
		int checked = 0;
		List<String> problems = new ArrayList<>();
		List<String[]> texts = List.of(new String[] {"duckdb", text("wf_recall_one")},
				new String[] {"duckdb", text("syntax_params_order")},
				new String[] {"qdrant", tck("T-PREP-4/program.vecDSL")},
				new String[] {"oracledb", withTargets(text("milvus_demo"), "oracledb")});
		for (String[] item : texts) {
			List<Diagnostic> diagnostics;
			try {
				diagnostics = Reg.R.coreConnection(item[0], null).prepare(item[1]).diagnostics();
			} catch (VdbcException error) {
				diagnostics = error.getDiagnostics();
			}
			for (Diagnostic d : diagnostics) {
				Map<String, Object> lsp = Projections.toLspDiagnostic(d);
				checked++;
				Map<String, Object> start = (Map<String, Object>) ((Map<String, Object>) lsp.get("range")).get("start");
				if (d.range() == null || !start.equals(Map.of("line", d.range().line() - 1, "character",
						d.range().column() - 1))) {
					problems.add(d.code() + ": range " + lsp.get("range") + " for " + d.range());
				}
				Map<String, Object> data = (Map<String, Object>) lsp.get("data");
				if (!String.valueOf(lsp.get("code")).equals(d.detail()) || !"vecdsl".equals(lsp.get("source"))
						|| !d.code().equals(data.get("vdbc"))) {
					problems.add(d.code() + ": code " + lsp.get("code") + ", source " + lsp.get("source"));
				}
				if (d.coverage() != null && !d.coverage().construct()
						.equals(((Map<String, Object>) data.get("coverage")).get("construct"))) {
					problems.add(d.code() + ": coverage row missing from data");
				}
				Map<String, Object> projected = Projections.toIrDiagnostic(d);
				if (!String.valueOf(projected.get("code")).equals(d.detail())
						|| !java.util.Objects.equals(projected.get("line"), d.range().line())) {
					problems.add(d.code() + ": projection 1 " + projected);
				}
			}
		}
		String reason = checked + " diagnostics projected to LSP (zero-based range, code = detail, source vecdsl, "
				+ "data.vdbc)";
		return problems.isEmpty() ? new String[] {"pass", reason}
				: new String[] {"fail", reason + "; " + String.join("; ", problems.subList(0, Math.min(4, problems.size())))};
	}

	static String[] checkHost() throws Exception {
		String host = Reg.R.capabilities("duckdb").versions().host();
		if (!host.equals(System.getProperty("java.version"))) {
			return new String[] {"fail", "versions().host is " + host + ", the JVM is "
					+ System.getProperty("java.version")};
		}
		String older = olderJava();
		if (older != null) {
			ProcessBuilder builder = new ProcessBuilder(older, "-cp", coreClassPath,
					"org.ftn.vecdsl.vdbc.tck.Adapter", "--probe", "load").redirectErrorStream(true);
			Process process = builder.start();
			String out = new String(process.getInputStream().readAllBytes(), StandardCharsets.UTF_8);
			int status = process.waitFor();
			boolean refused = status != 0 && out.contains("class file version 65");
			String last = out.strip().isEmpty() ? "" : out.strip().lines().reduce((a, b) -> b).orElse("");
			return refused ? new String[] {"pass", "versions().host = " + host + "; " + older
					+ " refused to load the core (class file version 65 = Java 21): " + last}
					: new String[] {"fail", "the core loaded below the minimum with " + older + ": " + last};
		}
		Map<String, Object> result = child(coreClassPath, List.of("-Dvecdsl.host.feature=17"),
				List.of("--probe", "load"), Map.of(), null);
		String message = String.valueOf(result.get("message"));
		boolean refused = Boolean.FALSE.equals(result.get("loaded")) && message.contains("Java 21");
		if (!refused) {
			return new String[] {"fail", "the core loaded below the minimum: " + result};
		}
		return new String[] {"pass", "versions().host = " + host + "; no JVM below 21 is installed here, so the host "
				+ "guard was run with the feature version set to 17 (as the Python adapter sets sys.version_info); "
				+ "it refused: " + message + "; a real Java 17 refuses the classes themselves (class file version 65)"};
	}

	static String olderJava() {
		for (String root : List.of("/usr/lib/jvm", System.getProperty("user.home") + "/.jdks",
				"C:/Program Files/Java", "C:/Program Files/Eclipse Adoptium")) {
			File folder = new File(root);
			File[] entries = folder.listFiles();
			if (entries == null) {
				continue;
			}
			for (File entry : entries) {
				Matcher m = Pattern.compile("(?:jdk|java|temurin)[-_]?(1[1-9]|20)\\b").matcher(entry.getName());
				File java = new File(entry, "bin/java");
				File exe = new File(entry, "bin/java.exe");
				if (m.find() && (java.isFile() || exe.isFile())) {
					return (java.isFile() ? java : exe).getPath();
				}
			}
		}
		return null;
	}

	/** Collects every event a connection emits. */
	static final class Collector implements Events.CoreListener {
		final boolean text;
		final List<Events.CoreEvent> events = new CopyOnWriteArrayList<>();

		Collector(boolean text) {
			this.text = text;
		}

		@Override
		public boolean includeProgramText() {
			return text;
		}

		@Override
		public void onCoreEvent(Events.CoreEvent event) {
			events.add(event);
		}
	}

	static String[] checkIns1() throws IOException {
		ConnectionImpl connection = Reg.R.coreConnection("duckdb", null);
		Collector collector = new Collector(false);
		connection.addListener(collector);
		PreparedStatement prepared = connection.prepare(text("duckdb_demo"));
		try {
			prepared.execute("createProducts");
		} catch (VdbcException e) {
			// VC005 at level Core
		}
		connection.close();
		List<String> names = collector.events.stream().map(Events.CoreEvent::name).toList();
		List<String> wanted = List.of("prepare.start", "prepare.end", "execute.start", "error", "connection.close");
		return new String[] {names.equals(wanted) ? "pass" : "fail", "events of prepare, execute and close: " + names};
	}

	static String[] checkIns2() throws Exception {
		Path tmp = Files.createTempDirectory("vdbc-tck-ins2-");
		Map<String, Object> result = child(coreClassPath, List.of(), List.of("--probe", "no-listener", ROOT.toString()),
				Map.of(), tmp);
		List<String> files;
		try (Stream<Path> list = Files.list(tmp)) {
			files = list.map(p -> p.getFileName().toString()).sorted().toList();
		}
		deleteTree(tmp);
		Object listeners = result.get("listeners");
		boolean ok = Long.valueOf(0).equals(listeners) && files.isEmpty() && Long.valueOf(0).equals(result.get("status"));
		return new String[] {ok ? "pass" : "fail", "a prepare with no listener registered: " + listeners
				+ " listeners, files written in the working folder: " + (files.isEmpty() ? "none" : files)};
	}

	static String[] checkIns3() throws Exception {
		String pom = Files.readString(ROOT.resolve("vdbc-java/core/pom.xml"), StandardCharsets.UTF_8);
		boolean declared = Pattern.compile("<(groupId|artifactId)>[^<]*opentelemetry", Pattern.CASE_INSENSITIVE)
				.matcher(pom).find();
		Map<String, Object> result = child(coreClassPath, List.of(), List.of("--probe", "otel", ROOT.toString()),
				Map.of(), null);
		Object loaded = result.get("otel");
		boolean ok = !declared && Long.valueOf(0).equals(loaded);
		return new String[] {ok ? "pass" : "fail", "vdbc-java/core/pom.xml declares "
				+ (declared ? "an OpenTelemetry dependency" : "no OpenTelemetry dependency")
				+ "; OpenTelemetry classes loaded by loading the core and preparing a program: " + loaded};
	}

	static String[] checkSec4() throws IOException {
		String sentinelText = "SENTINEL-VALUE-7f3a";
		float[] sentinelVector = {0.123456789f, 0.987654321f, 0.5f, 0.25f};
		Collector plain = new Collector(false);
		Collector consenting = new Collector(true);
		ConnectionImpl connection = Reg.R.coreConnection("duckdb", null);
		connection.addListener(plain);
		connection.addListener(consenting);
		PreparedStatement prepared = connection.prepare(tck("T-BIND-5/program.vecDSL"));
		prepared.bind("queryText", sentinelText);
		prepared.bind("queryVector", sentinelVector);
		for (Supplier<Object> run : List.<Supplier<Object>>of(() -> prepared.execute("keywords"),
				() -> prepared.execute("similar"), prepared::execute)) {
			try {
				run.get();
			} catch (VdbcException e) {
				// VC005 at level Core
			}
		}
		connection.close();
		List<Object> dumped = new ArrayList<>();
		for (Events.CoreEvent e : plain.events) {
			dumped.add(e.toJson());
		}
		String dump = Json.write(dumped);
		List<String> leaked = new ArrayList<>();
		for (String v : List.of(sentinelText, "0.12345679", "0.9876543", "0.123456789", "0.987654321")) {
			if (dump.contains(v)) {
				leaked.add(v);
			}
		}
		long withText = consenting.events.stream().filter(e -> e.programText() != null).count();
		long withoutText = plain.events.stream().filter(e -> e.programText() != null).count();
		boolean ok = leaked.isEmpty() && withoutText == 0 && withText > 0;
		return new String[] {ok ? "pass" : "fail", plain.events.size() + " events: bound values found "
				+ (leaked.isEmpty() ? "none" : leaked) + "; program text in " + withoutText
				+ " events without consent and " + withText + " with consent"};
	}

	/** T-INS-4 (SPEC 13, item 5): the recorder by VECDSL_EVENTS (a child JVM) and in code, with the sentinels. */
	@SuppressWarnings("unchecked")
	static String[] checkIns4(Map<String, Object> inputs) throws Exception {
		Map<String, Object> sentinels = (Map<String, Object>) inputs.get("sentinels");
		String program = String.valueOf(((Map<String, Object>) inputs.get("program")).get("text"));
		Path tmp = Files.createTempDirectory("vdbc-tck-ins4-");
		Path programFile = tmp.resolve("tck_ins.vecDSL");
		Files.writeString(programFile, program, StandardCharsets.UTF_8);
		Path byEnv = tmp.resolve("env.jsonl");
		Path inCode = tmp.resolve("code.jsonl");
		Path withText = tmp.resolve("text.jsonl");
		Map<String, String> env = new LinkedHashMap<>();
		env.put("VECDSL_EVENTS", byEnv.toString());
		env.put(String.valueOf(sentinels.get("variable")), String.valueOf(sentinels.get("credential")));
		Map<String, Object> result = child(withoutDrivers(), List.of(), List.of("--probe", "recorder",
				programFile.toString(), inCode.toString(), withText.toString(), String.valueOf(sentinels.get("bound")),
				String.valueOf(sentinels.get("url"))), env, tmp);
		List<String> problems = new ArrayList<>();
		if (!Long.valueOf(0).equals(result.get("status"))) {
			problems.add("the child JVM failed: " + result);
		}
		Map<String, List<Map<String, Object>>> files = new LinkedHashMap<>();
		for (Path file : List.of(byEnv, inCode, withText)) {
			List<Map<String, Object>> lines = new ArrayList<>();
			if (Files.isRegularFile(file)) {
				for (String line : Files.readAllLines(file, StandardCharsets.UTF_8)) {
					if (line.isBlank()) {
						continue;
					}
					try {
						lines.add(Json.parseObject(line));
					} catch (IllegalArgumentException e) {
						problems.add(file.getFileName() + ": a line that is not a JSON object");
					}
				}
			}
			files.put(file.getFileName().toString(), lines);
			if (lines.isEmpty()) {
				problems.add(file.getFileName() + ": no line recorded");
			}
			Set<String> names = new LinkedHashSet<>();
			for (Map<String, Object> line : lines) {
				for (String key : List.of("v", "session", "seq", "name", "timestamp_ns")) {
					if (!line.containsKey(key)) {
						problems.add(file.getFileName() + ": a line without " + key);
					}
				}
				names.add(String.valueOf(line.get("name")));
				if (String.valueOf(line.get("name")).startsWith("prepare.") && !line.containsKey("cache")
						&& "prepare.end".equals(line.get("name"))) {
					problems.add(file.getFileName() + ": prepare.end without cache");
				}
				String text = Json.write(line);
				for (String key : List.of("bound", "url", "credential")) {
					if (text.contains(String.valueOf(sentinels.get(key)))) {
						problems.add(file.getFileName() + ": the " + key + " sentinel is in a line");
					}
				}
				Map<String, Object> withoutProgram = new LinkedHashMap<>(line);
				withoutProgram.remove("program_text");
				if (Json.write(withoutProgram).contains(String.valueOf(sentinels.get("literal")))) {
					problems.add(file.getFileName() + ": the literal outside program_text");
				}
				boolean textual = line.get("program_text") != null;
				if (textual && !file.equals(withText)) {
					problems.add(file.getFileName() + ": program text without the flag");
				}
			}
			if (!names.contains("prepare.start") || !names.contains("prepare.end")) {
				problems.add(file.getFileName() + ": no prepare.start and prepare.end");
			}
		}
		boolean literalWithFlag = files.get("text.jsonl").stream()
				.anyMatch(l -> String.valueOf(l.get("program_text")).contains(String.valueOf(sentinels.get("literal"))));
		if (!literalWithFlag) {
			problems.add("text.jsonl: the program text is missing although the flag is set");
		}
		deleteTree(tmp);
		String reason = "recorder by VECDSL_EVENTS (" + files.get("env.jsonl").size() + " lines), in code ("
				+ files.get("code.jsonl").size() + " lines) and in code with the program-text flag ("
				+ files.get("text.jsonl").size() + " lines): v, session, seq, name, timestamp_ns on every line, "
				+ "prepare.end with cache, no bound, URL or credential sentinel, the literal only as program text with "
				+ "the flag";
		return problems.isEmpty() ? new String[] {"pass", reason}
				: new String[] {"fail", reason + "; problems: " + String.join("; ", problems.subList(0, Math.min(5, problems.size())))};
	}

	static void deleteTree(Path folder) {
		try (Stream<Path> walk = Files.walk(folder)) {
			for (Path p : walk.sorted(java.util.Comparator.reverseOrder()).toList()) {
				Files.deleteIfExists(p);
			}
		} catch (IOException e) {
			log("could not remove " + folder);
		}
	}

	/** The toolchain jar of the class path (the vecdsl-cli entry). */
	static String toolchainJar() {
		for (String entry : coreClassPath.split(File.pathSeparator)) {
			if (entry.contains("vecdsl-cli")) {
				return entry;
			}
		}
		return ROOT.resolve("vecdsl-cli/target/vecdsl-cli.jar").toString();
	}

	/**
	 * T-GEN-1: for every sample of org.ftn.vecDSL.tests/samples without its targets line (as the samples
	 * job gives it to the generators) and every target, the module the core prepares holds exactly the files
	 * {@code vecdsl gen --target all --lang java} writes for that target, byte for byte (the core's own
	 * vecdsl-manifest.json and vecdsl-refusals.json aside). One jar run per sample (28) and one prepare per sample and
	 * target (392) in a child JVM with a fresh module cache. A pair the core refuses at prepare is counted, not compared.
	 */
	@SuppressWarnings("unchecked")
	static String[] checkGen1() throws Exception {
		Path tmp = Files.createTempDirectory("vdbc-tck-gen1-");
		try {
			Map<String, Object> r = child(withoutDrivers(), List.of(), List.of("--probe", "gen1", ROOT.toString(),
					tmp.toString(), toolchainJar()), Map.of(), tmp);
			List<Object> problems = (List<Object>) r.get("problems");
			List<Object> refused = (List<Object>) r.get("refused");
			String reason = r.get("samples") + " samples, " + r.get("pairs") + " pairs of sample and target: " + r.get("compared")
					+ " modules equal to `vecdsl gen --lang java` (" + r.get("files") + " files), " + refused.size()
					+ " refused at prepare" + (refused.isEmpty() ? "" : " (" + refused.subList(0, Math.min(3, refused.size())) + ")");
			boolean ok = problems.isEmpty() && ((Number) r.get("compared")).longValue() > 0
					&& Long.valueOf(0).equals(r.get("status"));
			String text = ok ? reason : reason + "; " + problems.size() + " problems: " + problems.subList(0, Math.min(4,
					problems.size())) + (Long.valueOf(0).equals(r.get("status")) ? "" : "; child status " + r.get("status"));
			return new String[] {ok ? "pass" : "fail", text.length() > 600 ? text.substring(0, 600) : text};
		} finally {
			deleteTree(tmp);
		}
	}

	/**
	 * T-GEN-2 (the TypeScript adapter's checkGen2 for the Java core): a layout-only change hits the module
	 * cache and calls no generator; another target misses; an ahead-of-time module whose manifest matches is loaded
	 * without the generator, one whose manifest differs in the toolchain version or the host is not. A child JVM with
	 * a fresh cache and AOT directory.
	 */
	@SuppressWarnings("unchecked")
	static String[] checkGen2() throws Exception {
		Path tmp = Files.createTempDirectory("vdbc-tck-gen2-");
		try {
			Map<String, Object> r = child(withoutDrivers(), List.of(), List.of("--probe", "gen2", ROOT.toString(),
					tmp.toString()), Map.of(), tmp);
			Map<String, Object> first = (Map<String, Object>) r.get("first");
			Map<String, Object> layout = (Map<String, Object>) r.get("layout");
			Map<String, Object> target = (Map<String, Object>) r.get("target");
			Map<String, Object> aot = (Map<String, Object>) r.get("aot");
			Map<String, Object> aotToolchain = (Map<String, Object>) r.get("aot_toolchain");
			Map<String, Object> aotLang = (Map<String, Object>) r.get("aot_lang");
			boolean ok = Long.valueOf(0).equals(r.get("status")) && "miss".equals(first.get("cache"))
					&& Long.valueOf(2).equals(first.get("requests"))
					&& "hit".equals(layout.get("cache")) && Long.valueOf(1).equals(layout.get("requests"))
					&& "miss".equals(target.get("cache")) && Long.valueOf(2).equals(target.get("requests"))
					&& "aot".equals(aot.get("cache")) && Long.valueOf(1).equals(aot.get("requests"))
					&& "miss".equals(aotToolchain.get("cache")) && Long.valueOf(2).equals(aotToolchain.get("requests"))
					&& "miss".equals(aotLang.get("cache")) && Long.valueOf(2).equals(aotLang.get("requests"));
			return new String[] {ok ? "pass" : "fail", "first prepare " + first.get("cache") + " (" + first.get("requests")
					+ " toolchain requests); layout-only change " + layout.get("cache") + " (" + layout.get("requests")
					+ " request, no generation); another target " + target.get("cache") + " (" + target.get("requests")
					+ " requests); ahead-of-time module " + aot.get("cache") + " (" + aot.get("requests") + " request, no "
					+ "generation); ahead-of-time manifest with another toolchain version " + aotToolchain.get("cache")
					+ ", another host " + aotLang.get("cache")};
		} finally {
			deleteTree(tmp);
		}
	}

	static String[] selfCheck(String check, Map<String, Object> inputs) throws Exception {
		return switch (check) {
		case "T-PREP-6" -> checkPrep6();
		case "T-GEN-1" -> checkGen1();
		case "T-GEN-2" -> checkGen2();
		case "T-ERR-2" -> checkErr2();
		case "T-ERR-3" -> checkErr3();
		case "T-HOST-1" -> checkHost();
		case "T-INS-1" -> checkIns1();
		case "T-INS-2" -> checkIns2();
		case "T-INS-3" -> checkIns3();
		case "T-INS-4" -> checkIns4(inputs);
		default -> checkSec4();
		};
	}

	// ------------------------------------------------------------------------------------------------ probes

	/** The files of a folder, relative and with forward slashes, sorted. */
	static List<String> relativeFiles(Path folder) throws IOException {
		try (Stream<Path> walk = Files.walk(folder)) {
			return walk.filter(Files::isRegularFile).map(p -> folder.relativize(p).toString().replace('\\', '/')).sorted()
					.toList();
		}
	}

	static Set<String> folders(Path dir) throws IOException {
		Set<String> found = new TreeSet<>();
		if (Files.isDirectory(dir)) {
			try (Stream<Path> list = Files.list(dir)) {
				list.filter(Files::isDirectory).map(p -> p.getFileName().toString()).filter(n -> !n.startsWith("."))
						.forEach(found::add);
			}
		}
		return found;
	}

	/** T-GEN-1 in a child JVM: a fresh cache; per sample one jar run, per target one prepare and the comparison. */
	static void probeGen1(Path root, Path work, String jar, Map<String, Object> result) throws Exception {
		Path cache = work.resolve("cache");
		CoreRegistry registry = CoreRegistry.instance();
		registry.configure(new Registry.CoreOptions(cache, null));
		Set<String> own = Set.of("vecdsl-manifest.json", "vecdsl-refusals.json");
		long samples = 0;
		long pairs = 0;
		long compared = 0;
		long files = 0;
		List<String> refused = new ArrayList<>();
		List<String> problems = new ArrayList<>();
		List<Path> sources;
		try (Stream<Path> list = Files.list(root.resolve("org.ftn.vecDSL.tests/samples"))) {
			sources = list.filter(p -> p.getFileName().toString().endsWith(".vecDSL")).sorted().toList();
		}
		for (Path sample : sources) {
			samples++;
			String name = sample.getFileName().toString();
			String text = String.join("\n", Files.readString(sample, StandardCharsets.UTF_8).replace("\r\n", "\n")
					.lines().filter(l -> !l.matches("^targets \\[[^\\]]*\\]$")).toList());
			Path source = work.resolve(name);
			Files.writeString(source, text, StandardCharsets.UTF_8);
			Path generated = work.resolve(name + ".gen");
			Process gen = new ProcessBuilder(Path.of(System.getProperty("java.home"), "bin", "java").toString(), "-jar", jar,
					"gen", source.toString(), "--target", "all", "--lang", "java", "-o", generated.toString())
					.redirectErrorStream(true).start();
			String said = new String(gen.getInputStream().readAllBytes(), StandardCharsets.UTF_8);
			if (gen.waitFor() != 0) {
				problems.add(name + ": vecdsl gen exit " + gen.exitValue() + " " + said.substring(Math.max(0, said.length() - 200)));
				continue;
			}
			for (String target : folders(generated)) {
				pairs++;
				Set<String> before = folders(cache);
				try {
					registry.coreConnection(target, null).prepare(text);
				} catch (VdbcException e) {
					refused.add(name + "@" + target + " " + e.getCode());
					continue;
				}
				Set<String> added = folders(cache);
				added.removeAll(before);
				if (added.size() != 1) {
					problems.add(name + "@" + target + ": " + added.size() + " new module folders in the cache");
					continue;
				}
				Path module = cache.resolve(added.iterator().next());
				List<String> mine = new ArrayList<>(relativeFiles(module));
				mine.removeIf(own::contains);
				List<String> theirs = relativeFiles(generated.resolve(target)).stream().map(f -> target + "/" + f).toList();
				if (!mine.equals(theirs)) {
					List<String> onlyMine = new ArrayList<>(mine);
					onlyMine.removeAll(theirs);
					List<String> onlyTheirs = new ArrayList<>(theirs);
					onlyTheirs.removeAll(mine);
					problems.add(name + "@" + target + ": files differ: module " + onlyMine + ", gen " + onlyTheirs);
					continue;
				}
				for (String file : mine) {
					files++;
					if (!java.util.Arrays.equals(Files.readAllBytes(module.resolve(file)), Files.readAllBytes(generated.resolve(file)))) {
						problems.add(name + "@" + target + ": " + file + " differs");
					}
				}
				compared++;
			}
		}
		result.put("samples", samples);
		result.put("pairs", pairs);
		result.put("compared", compared);
		result.put("files", files);
		result.put("refused", refused);
		result.put("problems", problems);
	}

	/** T-GEN-2 in a child JVM: fresh cache and AOT directories, the cache value of each prepare.end and the number of
	 * toolchain requests (a miss is two: the analysis and the generation; a hit or an AOT module one). */
	static void probeGen2(Path root, Path work, Map<String, Object> result) throws Exception {
		Path cache = work.resolve("cache");
		Path aotDir = work.resolve("aot");
		Files.createDirectories(aotDir);
		CoreRegistry registry = CoreRegistry.instance();
		registry.configure(new Registry.CoreOptions(cache, aotDir));
		List<String> caches = new CopyOnWriteArrayList<>();
		registry.addListener(new Events.CoreListener() {
			@Override
			public void onCoreEvent(Events.CoreEvent event) {
				if (event.name().equals("prepare.end")) {
					caches.add(event.cache());
				}
			}

			@Override
			public boolean includeProgramText() {
				return false;
			}
		});
		org.ftn.vecdsl.vdbc.core.ToolchainBridge bridge = org.ftn.vecdsl.vdbc.core.ToolchainBridge.BRIDGE;
		Supplier<long[]> counts = () -> new long[] {bridge.served().size()};
		String text = read(root.resolve("spec/conformance/duckdb_demo/program.vecDSL"));
		Connection connection = registry.coreConnection("duckdb", null);
		long[] before = counts.get();
		connection.prepare(text);
		long[] after = counts.get();
		result.put("first", Map.of("cache", caches.get(caches.size() - 1), "requests", after[0] - before[0]));
		String module = folders(cache).iterator().next();
		before = counts.get();
		String relaid = String.join("\n", text.lines().map(l -> l.isBlank() ? l : "  " + l).toList()) + "\n\n// layout only\n";
		connection.prepare(relaid);
		after = counts.get();
		result.put("layout", Map.of("cache", caches.get(caches.size() - 1), "requests", after[0] - before[0]));
		before = counts.get();
		registry.coreConnection("lancedb", null).prepare(String.join("\n", text.lines().filter(l -> !l.startsWith("targets"))
				.toList()));
		after = counts.get();
		result.put("target", Map.of("cache", caches.get(caches.size() - 1), "requests", after[0] - before[0]));
		// ahead of time: the module's folder becomes an AOT module; the cache is emptied so only the AOT directory serves it
		Path aotModule = aotDir.resolve("duckdb_demo");
		Files.createDirectories(aotModule);
		Path from = cache.resolve(module);
		for (String file : relativeFiles(from)) {
			Files.createDirectories(aotModule.resolve(file).getParent());
			Files.copy(from.resolve(file), aotModule.resolve(file));
		}
		for (String folder : folders(cache)) {
			deleteTree(cache.resolve(folder));
		}
		before = counts.get();
		connection.prepare(text);
		after = counts.get();
		result.put("aot", Map.of("cache", caches.get(caches.size() - 1), "requests", after[0] - before[0]));
		// a manifest that differs in a key part (the toolchain version, then the host) is not loaded
		Path manifestPath = aotModule.resolve("vecdsl-manifest.json");
		for (String[] part : List.of(new String[] {"toolchain", "-other"}, new String[] {"lang", "typescript"})) {
			for (String folder : folders(cache)) {
				deleteTree(cache.resolve(folder));
			}
			String saved = Files.readString(manifestPath, StandardCharsets.UTF_8);
			Map<String, Object> manifest = Json.parseObject(saved);
			manifest.put(part[0], part[0].equals("lang") ? part[1] : manifest.get(part[0]) + part[1]);
			Files.writeString(manifestPath, Json.write(manifest), StandardCharsets.UTF_8);
			before = counts.get();
			connection.prepare(text);
			after = counts.get();
			result.put("aot_" + part[0], Map.of("cache", caches.get(caches.size() - 1), "requests", after[0] - before[0]));
			Files.writeString(manifestPath, saved, StandardCharsets.UTF_8);
		}
	}

	/** The work of a child JVM: prints one JSON line. */
	static int probe(String[] args) {
		PrintStream out = System.out;
		Map<String, Object> result = new LinkedHashMap<>();
		try {
			switch (args[1]) {
			case "connect" -> {
				try (Connection c = CoreRegistry.instance().connect(args[2])) {
					result.put("code", null);
					result.put("message", c.toString());
				} catch (VdbcException e) {
					result.put("code", e.getCode());
					result.put("class", Errors.apiClass(e));
					result.put("message", e.getMessage());
				}
			}
			case "missing-toolchain" -> {
				try {
					CoreRegistry.instance().prepare("script s\n", "duckdb");
					result.put("code", null);
				} catch (VdbcException e) {
					result.put("code", e.getCode());
					result.put("class", Errors.apiClass(e));
					result.put("transient", e.isTransient());
					result.put("category", lower(e.getCategory()));
					result.put("detail", e.getDiagnostics().get(0).detail());
					result.put("message", e.getMessage());
				}
			}
			case "load" -> {
				try {
					Registry registry = Registry.get();
					registry.capabilities("duckdb");
					result.put("loaded", true);
					result.put("message", "");
				} catch (Throwable e) {
					Throwable root = e;
					while (root.getCause() != null) {
						root = root.getCause();
					}
					result.put("loaded", false);
					result.put("message", String.valueOf(root.getMessage()));
				}
			}
			case "gen1" -> probeGen1(Path.of(args[2]), Path.of(args[3]), args[4], result);
			case "gen2" -> probeGen2(Path.of(args[2]), Path.of(args[3]), result);
			case "no-listener" -> {
				Path root = Path.of(args[2]);
				CoreRegistry.instance().coreConnection("duckdb", null)
						.prepare(read(root.resolve("spec/conformance/duckdb_demo/program.vecDSL")));
				result.put("listeners", (long) eventsGlobalCount());
			}
			case "otel" -> {
				Path root = Path.of(args[2]);
				System.setOut(new PrintStream(new java.io.ByteArrayOutputStream()));
				CoreRegistry.instance().coreConnection("duckdb", null)
						.prepare(read(root.resolve("spec/conformance/duckdb_demo/program.vecDSL")));
				long otel = 0;
				for (Class<?> loaded : loadedClasses()) {
					if (loaded.getName().contains("opentelemetry")) {
						otel++;
					}
				}
				result.put("otel", otel);
			}
			case "recorder" -> {
				String program = read(Path.of(args[2]));
				Events.JsonLinesRecorder code = new Events.JsonLinesRecorder(Path.of(args[3]));
				Events.JsonLinesRecorder text = new Events.JsonLinesRecorder(Path.of(args[4]), true);
				CoreRegistry registry = CoreRegistry.instance();
				registry.addListener(code);
				try (Connection connection = registry.connect("vecdsl:duckdb:http://" + args[6] + ":9/db", Map.of(),
						System::getenv)) {
					connection.addListener(text);
					PreparedStatement prepared = connection.prepare(program);
					prepared.bind("title", args[5]);
					try {
						prepared.execute();
					} catch (VdbcException e) {
						result.put("execute", e.getCode());
					}
				}
				result.put("ok", true);
			}
			default -> result.put("error", "unknown probe " + args[1]);
			}
		} catch (Throwable e) {
			result.put("error", e.toString());
		}
		out.println(Json.write(result));
		out.flush();
		return 0;
	}

	private static int eventsGlobalCount() {
		try {
			var field = Events.class.getDeclaredField("GLOBAL");
			field.setAccessible(true);
			return ((List<?>) field.get(null)).size();
		} catch (ReflectiveOperationException e) {
			return -1;
		}
	}

	/** The classes the JVM loaded so far that are visible from the system loader (approximation). */
	private static List<Class<?>> loadedClasses() {
		List<Class<?>> classes = new ArrayList<>();
		for (Package p : Package.getPackages()) {
			if (p.getName().contains("opentelemetry")) {
				try {
					classes.add(Class.forName(p.getName() + ".package-info"));
				} catch (ClassNotFoundException e) {
					classes.add(Adapter.class);
				}
			}
		}
		return classes;
	}

	// ------------------------------------------------------------------------------------------------ the loop

	/**
	 * One case. Against a server (a Qdrant or PostgreSQL URL, Servers) the adapter takes an inventory of the server's
	 * objects before the case and drops what the case created after it, with tcklib/servers.py, as the Python adapter
	 * does: no case sees another's leftovers, and a run leaves the server as it found it.
	 */
	@SuppressWarnings("unchecked")
	static Map<String, Object> answer(Map<String, Object> message) {
		Map<String, Object> inputs = (Map<String, Object>) message.get("inputs");
		String url = inputs == null || inputs.get("connection") == null ? "core" : String.valueOf(inputs.get("connection"));
		if (url.equals("core") || !Servers.isServer(url) || !Execute.hasDriver(Execute.vendorOf(url))) {
			return answerOne(message);
		}
		Map<String, Object> reply;
		try {
			Map<String, Object> before = Servers.inventory(url);
			try {
				reply = answerOne(message);
			} finally {
				List<Object> dropped = Servers.reset(url, before);
				if (!dropped.isEmpty()) {
					log("reset after " + message.get("check") + " " + message.get("case") + ": dropped " + dropped);
				}
			}
		} catch (IOException | RuntimeException e) {
			e.printStackTrace(LOG);
			reply = new LinkedHashMap<>();
			reply.put("type", "result");
			reply.put("check", message.get("check"));
			reply.put("case", message.get("case"));
			reply.put("status", "fail");
			reply.put("reason", "the reset of the server between cases failed: " + e.getClass().getSimpleName() + ": "
					+ e.getMessage());
		}
		return reply;
	}

	@SuppressWarnings("unchecked")
	static Map<String, Object> answerOne(Map<String, Object> message) {
		String check = String.valueOf(message.get("check"));
		Map<String, Object> reply = new LinkedHashMap<>();
		reply.put("type", "result");
		reply.put("check", check);
		reply.put("case", message.get("case"));
		Map<String, Object> inputs = (Map<String, Object>) message.get("inputs");
		String url = inputs.get("connection") == null ? "core" : String.valueOf(inputs.get("connection"));
		if (NOT_YET.containsKey(check)) {
			reply.put("status", "skip");
			reply.put("reason", NOT_YET.get(check));
			return reply;
		}
		if (!url.equals("core")) {
			String vendor = Execute.vendorOf(url);
			if (!Execute.hasDriver(vendor)) {
				reply.put("status", "skip");
				reply.put("reason", "level VDBC Execute: no Java vendor driver for '" + vendor + "' is on the class path "
						+ "(io.github.evolvec.vecdsl:vecdsl-driver-" + vendor + ")");
				return reply;
			}
		}
		if (SELF_CHECKS.contains(check)) {
			String[] verdict;
			try {
				verdict = selfCheck(check, inputs);
				if (check.equals("T-ERR-2") && !url.equals("core") && verdict[0].equals("pass")) {
					String[] more = Execute.checkErr2Execute(url);
					verdict = new String[] {more[0], verdict[1] + "; " + more[1]};
				}
			} catch (Exception | LinkageError e) {
				verdict = new String[] {"fail", e.getClass().getSimpleName() + ": " + e.getMessage()};
				e.printStackTrace(LOG);
			}
			log(check + ": " + verdict[0] + ": " + verdict[1]);
			reply.put("status", verdict[0]);
			reply.put("reason", verdict[1]);
			reply.put("observed", Map.of("steps", List.of()));
			return reply;
		}
		if (STEP_CHECKS.contains(check)) {
			reply.put("status", "pass");
			reply.put("observed", perform(message));
			return reply;
		}
		if (url.equals("core")) {
			reply.put("status", "skip");
			reply.put("reason", "an Execute check needs a connection URL (--url)");
			return reply;
		}
		return Execute.answer(message, reply);
	}

	@SuppressWarnings("unchecked")
	public static void main(String[] args) throws IOException {
		if (args.length >= 2 && args[0].equals("--probe")) {
			System.exit(probe(args));
		}
		if (args.length >= 1 && args[0].equals("--in-folder")) {
			// a child JVM of the Execute half: one payload in, one answer out, in the case's folder
			PrintStream answer = new PrintStream(new java.io.FileOutputStream(java.io.FileDescriptor.out), true,
					StandardCharsets.UTF_8);
			System.setOut(LOG);
			Map<String, Object> payload = Json.parseObject(new BufferedReader(new InputStreamReader(System.in,
					StandardCharsets.UTF_8)).readLine());
			cacheDir = payload.get("cacheDir") == null ? Files.createTempDirectory("vdbc-tck-cache-")
					: Path.of(String.valueOf(payload.get("cacheDir")));
			Reg.R.configure(new Registry.CoreOptions(cacheDir, null));
			answer.println(Json.write(Execute.inFolder(payload)));
			answer.flush();
			System.exit(0);
		}
		PrintStream protocol = new PrintStream(new java.io.FileOutputStream(java.io.FileDescriptor.out), true,
				StandardCharsets.UTF_8);
		System.setOut(LOG);
		BufferedReader in = new BufferedReader(new InputStreamReader(System.in, StandardCharsets.UTF_8));
		String line;
		while ((line = in.readLine()) != null) {
			if (line.isBlank()) {
				continue;
			}
			Map<String, Object> message = Json.parseObject(line);
			Object kind = message.get("type");
			Map<String, Object> reply = new LinkedHashMap<>();
			if ("hello".equals(kind)) {
				Map<String, Object> options = message.get("hostOptions") instanceof Map<?, ?> m
						? new LinkedHashMap<>((Map<String, Object>) m) : Map.of();
				Path cache = options.containsKey("cacheDir") ? Path.of(String.valueOf(options.get("cacheDir")))
						: Files.createTempDirectory("vdbc-tck-cache-");
				cacheDir = cache;
				Reg.R.configure(new Registry.CoreOptions(cache, null));
				reply.put("type", "hello");
				reply.put("protocol", PROTOCOL);
				reply.put("adapter", NAME);
				reply.put("version", Core.CORE_VERSION);
				reply.put("host", message.get("host"));
				List<String> implemented = new ArrayList<>(STEP_CHECKS);
				implemented.addAll(SELF_CHECKS);
				implemented.addAll(Execute.RESULT_CHECKS);
				implemented.addAll(Execute.EXECUTE_SELF);
				implemented.sort(null);
				reply.put("implements", implemented);
			} else if ("case".equals(kind)) {
				log("case " + message.get("check") + " " + message.get("case"));
				try {
					reply = answer(message);
				} catch (RuntimeException | LinkageError e) {
					e.printStackTrace(LOG);
					reply.put("type", "result");
					reply.put("check", message.get("check"));
					reply.put("case", message.get("case"));
					reply.put("status", "fail");
					reply.put("reason", "the adapter failed: " + e);
				}
			} else if ("shutdown".equals(kind)) {
				protocol.println(Json.write(Map.of("type", "bye")));
				protocol.flush();
				System.exit(0);
			} else {
				reply.put("type", "error");
				reply.put("message", "unknown message type " + kind);
			}
			protocol.println(Json.write(reply));
			protocol.flush();
		}
		System.exit(0);
	}
}
