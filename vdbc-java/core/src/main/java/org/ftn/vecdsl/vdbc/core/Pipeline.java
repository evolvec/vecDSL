/*
 * VDBC 0.1 core for Java (io.github.evolvec.vecdsl:vecdsl-driver). Apache-2.0.
 */
package org.ftn.vecdsl.vdbc.core;

import java.io.IOException;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.ArrayList;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.Objects;
import java.util.concurrent.locks.ReentrantLock;
import java.util.regex.Matcher;
import java.util.regex.Pattern;

import org.ftn.vecdsl.vdbc.Connection.ConcealedPolicy;
import org.ftn.vecdsl.vdbc.CoverageRow;
import org.ftn.vecdsl.vdbc.Diagnostic;
import org.ftn.vecdsl.vdbc.Listener;
import org.ftn.vecdsl.vdbc.ParameterInfo;
import org.ftn.vecdsl.vdbc.ProvenanceEntry;
import org.ftn.vecdsl.vdbc.ResultSet;
import org.ftn.vecdsl.vdbc.StatementInfo;
import org.ftn.vecdsl.vdbc.StatementResult;
import org.ftn.vecdsl.vdbc.VdbcException;

/**
 * The preparation pipeline (SPEC 6.4, steps 1 to 6), a port of the Python core's {@code _pipeline} and
 * {@code _prepare_locked}: the same requests to the toolchain, the same mapping of its answer to diagnostics,
 * provenance, findings and parameters, the same attribution of a diagnostic to the statement whose span contains its
 * offset, and the same messages, so that the three hosts agree on every host-neutral answer. The host-specific part is
 * the generated module: the host is {@code java}, so the refusals ({@code VC003}) are those of the Java printers.
 */
final class Pipeline {

	private Pipeline() {
	}

	static final String SYNTAX = "org.eclipse.xtext.diagnostics.Diagnostic.Syntax";
	static final String LINKING = "org.eclipse.xtext.diagnostics.Diagnostic.Linking";
	static final String COVERAGE = "vecdsl.coverage.unsupported";
	static final String HOST = "java";
	static final int TOOLCHAIN_STEP_FAILED = -32000;

	/** D15's lock, in-process: one preparation at a time per JVM. */
	static final ReentrantLock PREPARE_LOCK = new ReentrantLock(true);

	/** One statement of a prepared program (SPEC 9.3) before a driver sees it. */
	static final class Stmt {
		final StatementInfo info;
		final Map<String, Object> method;
		final ResultSet.ScoreInfo score;
		final List<ResultSet.ColumnInfo> columns;
		final List<String> env;
		final List<Boolean> generationPending;

		Stmt(StatementInfo info, Map<String, Object> method, ResultSet.ScoreInfo score,
				List<ResultSet.ColumnInfo> columns, List<String> env, List<Boolean> generationPending) {
			this.info = info;
			this.method = method;
			this.score = score;
			this.columns = columns;
			this.env = env;
			this.generationPending = generationPending;
		}
	}

	/** The state of one prepared program. */
	static final class Prepared {
		final String target;
		final String text;
		final Map<String, Object> ir;
		final String irHash;
		final List<Diagnostic> diagnostics;
		final List<Stmt> statements;
		final List<ParameterInfo> parameters;
		ModuleCache.Module module;
		final ConcealedPolicy policy;
		final String toolchain;
		final String build;
		final List<Ir.VectorUse> vectorUses;
		/** Statement index to the parameters an eq, neq, in or not_in compares. */
		final Map<Integer, List<String>> nullCompared;
		/** Parameter of type records to its binary32 fields. */
		final Map<String, List<String>> binary32Fields;
		final String cache;
		List<Plan> plans;

		Prepared(String target, String text, Map<String, Object> ir, String irHash, List<Diagnostic> diagnostics,
				List<Stmt> statements, List<ParameterInfo> parameters, ModuleCache.Module module,
				ConcealedPolicy policy, String toolchain, String build, String cache) {
			this.target = target;
			this.text = text;
			this.ir = ir;
			this.irHash = irHash;
			this.diagnostics = new ArrayList<>(diagnostics);
			this.statements = statements;
			this.parameters = parameters;
			this.module = module;
			this.policy = policy;
			this.toolchain = toolchain;
			this.build = build;
			this.vectorUses = Ir.queryVectorUses(Ir.map(ir.get("program")));
			this.nullCompared = Ir.nullCompared(Ir.map(ir.get("program")));
			this.binary32Fields = Ir.binary32Fields(Ir.map(ir.get("program")));
			this.cache = cache;
		}

		/** The finding of a program whose generated module the toolchain could not produce or load, if any. */
		Diagnostic unplanned() {
			for (Diagnostic d : diagnostics) {
				if ("VI000".equals(d.code())) {
					return d;
				}
			}
			return null;
		}
	}

	/** Line and column positions of UTF-16 offsets in a program text (Java strings count UTF-16 code units). */
	static final class Positions {
		private final List<Integer> starts = new ArrayList<>();
		private final String text;

		Positions(String text) {
			this.text = text;
			starts.add(0);
			for (int i = 0; i < text.length(); i++) {
				if (text.charAt(i) == '\n') {
					starts.add(i + 1);
				}
			}
		}

		int[] at(int offset) {
			int low = 0;
			int high = starts.size() - 1;
			while (low < high) {
				int middle = (low + high + 1) / 2;
				if (starts.get(middle) <= offset) {
					low = middle;
				} else {
					high = middle - 1;
				}
			}
			return new int[] {low + 1, offset - starts.get(low) + 1};
		}

		/** The offset of a 1-based line and column, as the Python core's {@code _ir.offset_of} computes it. */
		int offsetOf(int line, int column) {
			int index = Math.min(Math.max(line, 1), starts.size()) - 1;
			int base = line <= starts.size() ? starts.get(index) : lastLineStart();
			return base + Math.max(0, column - 1);
		}

		private int lastLineStart() {
			// a line past the last: offset_of stops at the last line start it reached
			return starts.get(starts.size() - 1);
		}

		Diagnostic.SourceRange range(int line, int column, int length) {
			int offset = offsetOf(line, column);
			int[] end = at(offset + length);
			return new Diagnostic.SourceRange(offset, length, line, column, end[0], end[1]);
		}

		Diagnostic.SourceRange span(Map<String, Object> span) {
			int offset = ((Number) span.get("offset")).intValue();
			int length = ((Number) span.get("length")).intValue();
			int[] start = at(offset);
			int[] end = at(offset + length);
			return new Diagnostic.SourceRange(offset, length, start[0], start[1], end[0], end[1]);
		}

		String text() {
			return text;
		}
	}

	static Diagnostic.Source sourceOf(String code) {
		if (SYNTAX.equals(code)) {
			return Diagnostic.Source.PARSER;
		}
		if (LINKING.equals(code)) {
			return Diagnostic.Source.LINKER;
		}
		if (COVERAGE.equals(code)) {
			return Diagnostic.Source.COVERAGE;
		}
		return Diagnostic.Source.VALIDATOR;
	}

	static String vdbcCode(String code) {
		if (SYNTAX.equals(code)) {
			return "VP000";
		}
		if (LINKING.equals(code)) {
			return "VV001";
		}
		if (COVERAGE.equals(code)) {
			return "VC001";
		}
		return "VV000";
	}

	/** Whether a vecDSL or IR version x.y lies in the core's range >=1.0,<2.0. */
	static boolean inRange(String version) {
		Matcher m = Pattern.compile("(\\d+)\\.(\\d+)(?:\\.\\d+)?").matcher(version == null ? "" : version.strip());
		if (!m.matches()) {
			return false;
		}
		int major = Integer.parseInt(m.group(1));
		int minor = Integer.parseInt(m.group(2));
		return (major > 1 || (major == 1 && minor >= 0)) && major < 2;
	}

	static CoverageIndex index(String target) {
		CoverageIndex index = CoverageIndex.find(target);
		if (index == null) {
			throw Errors.capability("VC005", "no vendor " + Core.repr(target) + ": the core has a coverage index for "
					+ String.join(", ", CoverageIndex.vendors()));
		}
		return index;
	}

	static VdbcException internal(ToolchainBridge.Failure failure) {
		Diagnostic d = new Diagnostic(Diagnostic.Severity.ERROR, "VI000", failure.detail(), Diagnostic.Source.PLANNER,
				failure.getMessage(), null, null, null, null, null, null, null);
		return new Errors.InternalError(failure.getMessage(), List.of(d), failure);
	}

	/** VI000 for a toolchain failure; VT000 for a request stopped at the deadline of its prepare (D33). */
	static VdbcException toolchainError(ToolchainBridge.Failure failure) {
		if (Deadline.DETAIL.equals(failure.detail())) {
			String message = "prepare did not finish before its deadline: " + failure.getMessage();
			Diagnostic d = new Diagnostic(Diagnostic.Severity.ERROR, "VT000", Deadline.DETAIL, Diagnostic.Source.PLANNER,
					message, null, null, null, null, null, null, null);
			return Errors.of("VT000", message, List.of(d), null, failure);
		}
		return internal(failure);
	}

	static Map<String, Object> toolchainInitialize() {
		Core.fixOptions();
		try {
			return ToolchainBridge.BRIDGE.initialize(Deadline.prepareEnd());
		} catch (ToolchainBridge.Failure failure) {
			throw toolchainError(failure);
		}
	}

	static Map<String, Object> toolchainRequest(String method, Map<String, Object> params) {
		Core.fixOptions();
		try {
			return ToolchainBridge.BRIDGE.request(method, params, Deadline.prepareEnd());
		} catch (ToolchainBridge.Failure failure) {
			throw toolchainError(failure);
		}
	}

	/** SPEC 6.4: the pipeline with its events, under the prepare lock. */
	static Prepared run(String target, String text, Map<String, Object> irDocument, ConcealedPolicy policy,
			boolean nativeScore, DriverView driver, List<Listener> listeners) {
		CoverageIndex index = index(target);
		if (nativeScore && (driver == null || !driver.features().nativeScore())) {
			throw Errors.capability("VC007",
					"the native score was requested, and no driver for " + target + " declares the feature nativeScore");
		}
		if (irDocument != null) {
			String version = String.valueOf(irDocument.get("vecdsl-ir"));
			if (!inRange(version)) {
				String message = "the IR document has vecdsl-ir " + version + ", outside the core's range "
						+ Core.VECDSL_RANGE;
				Diagnostic d = new Diagnostic(Diagnostic.Severity.ERROR, "VV002", "VV002", Diagnostic.Source.VALIDATOR,
						message, null, null, null, null, null, null, null);
				throw Errors.prepare("VV002", message, List.of(d));
			}
		}
		long deadlineEnd = Deadline.prepareEnd();
		boolean locked;
		try {
			locked = PREPARE_LOCK.tryLock(Math.max(0, deadlineEnd - System.nanoTime()),
					java.util.concurrent.TimeUnit.NANOSECONDS);
		} catch (InterruptedException e) {
			Thread.currentThread().interrupt();
			locked = false;
		}
		if (!locked) {
			String message = "prepare did not finish before its deadline: another prepare held the toolchain";
			Diagnostic d = new Diagnostic(Diagnostic.Severity.ERROR, "VT000", Deadline.DETAIL, Diagnostic.Source.PLANNER,
					message, null, null, null, null, null, null, null);
			throw Errors.of("VT000", message, List.of(d), null, null);
		}
		try {
			long started = System.nanoTime();
			Events.emit(listeners, new Events.Builder("prepare.start", target).text(text));
			String[] hit = {"cache.none"};
			Prepared prepared;
			try {
				prepared = prepareLocked(target, index, text, irDocument, policy, hit);
			} catch (VdbcException error) {
				Events.Builder e = Core.errorFields(new Events.Builder("error", target).text(text), error);
				Events.emit(listeners, e);
				List<String> codes = new ArrayList<>();
				for (Diagnostic d : error.getDiagnostics()) {
					codes.add(d.code());
				}
				codes.add(hit[0]);
				Events.Builder end = new Events.Builder("prepare.end", target).text(text).codes(codes);
				end.durationMillis = (System.nanoTime() - started) / 1e6;
				end.size = (long) error.getDiagnostics().size();
				end.cache = cacheOf(hit[0]);
				Events.emit(listeners, end);
				throw error;
			}
			List<String> codes = new ArrayList<>();
			for (Diagnostic d : prepared.diagnostics) {
				codes.add(d.code());
			}
			codes.add(hit[0]);
			Events.Builder end = new Events.Builder("prepare.end", target).text(prepared.text).codes(codes);
			end.durationMillis = (System.nanoTime() - started) / 1e6;
			end.size = (long) prepared.diagnostics.size();
			end.cache = cacheOf(hit[0]);
			Events.emit(listeners, end);
			return prepared;
		} finally {
			PREPARE_LOCK.unlock();
		}
	}

	private static String cacheOf(String hit) {
		return switch (hit) {
		case "cache.hit" -> "hit";
		case "cache.miss" -> "miss";
		case "cache.aot" -> "aot";
		default -> null;
		};
	}

	@SuppressWarnings("unchecked")
	private static Prepared prepareLocked(String target, CoverageIndex index, String text,
			Map<String, Object> irDocument, ConcealedPolicy policy, String[] hit) {
		Map<String, Object> described = toolchainInitialize();
		String toolchain = String.valueOf(described.get("toolchain"));
		String build = described.get("build") == null ? "" : String.valueOf(described.get("build"));
		Map<String, Object> params = new LinkedHashMap<>();
		params.put("target", target);
		if (irDocument != null) {
			params.put("ir", irDocument);
		} else {
			params.put("text", text);
		}
		Map<String, Object> answer;
		try {
			answer = toolchainRequest("prepare", params);
		} catch (VdbcException error) {
			Finding linking = irDocument != null ? irLinking(error) : null;
			if (linking == null) {
				throw error;
			}
			throw Errors.prepare("VV001", "the program has 1 error(s): " + linking.message,
					List.of(linking.freeze()));
		}
		if (irDocument != null) {
			text = answer.get("text") == null ? "" : String.valueOf(answer.get("text"));
		}
		Positions positions = new Positions(text);
		List<Finding> diagnostics = new ArrayList<>();
		for (Object item : Ir.list(answer.get("diagnostics"))) {
			Map<String, Object> d = (Map<String, Object>) item;
			String code = String.valueOf(d.get("code"));
			Diagnostic.Severity severity = severity(String.valueOf(d.getOrDefault("severity", "error")));
			int line = d.get("line") instanceof Number n && n.intValue() != 0 ? n.intValue() : 1;
			int column = d.get("column") instanceof Number n && n.intValue() != 0 ? n.intValue() : 1;
			diagnostics.add(new Finding(severity, vdbcCode(code), code, sourceOf(code), String.valueOf(d.get("message")))
					.range(positions.range(line, column, 0)));
		}
		Object admitted = answer.containsKey("admitted") ? answer.get("admitted") : Boolean.TRUE;
		if (!Boolean.TRUE.equals(admitted)) {
			diagnostics.add(new Finding(Diagnostic.Severity.ERROR, "VC004", "VC004", Diagnostic.Source.COVERAGE,
					"the program's targets list excludes the target " + target));
		}
		List<Finding> errors = diagnostics.stream().filter(d -> d.severity == Diagnostic.Severity.ERROR).toList();
		if (!errors.isEmpty()) {
			String first = errors.get(0).code;
			boolean same = errors.stream().allMatch(e -> e.code.equals(first));
			String code = same ? first : errors.stream().anyMatch(e -> e.code.equals("VC004")) ? "VC004" : first;
			throw Errors.prepare(code, "the program has " + errors.size() + " error(s): " + errors.get(0).message,
					Finding.freeze(diagnostics));
		}
		Map<String, Object> ir = Ir.map(answer.get("ir"));
		String irHash = String.valueOf(answer.get("irHash"));
		if (ir == null) {
			throw Errors.internal("the toolchain returned no IR for a program without errors");
		}
		Map<String, Object> program = Ir.map(ir.get("program"));
		List<Object> methods = Ir.list(program.get("methods"));
		List<Object> listed = Ir.list(answer.get("statements"));
		if (listed.size() != methods.size()) {
			throw Errors.internal(
					"the toolchain explained " + listed.size() + " statements, the IR has " + methods.size());
		}
		List<String> labels = new ArrayList<>();
		for (Object m : methods) {
			labels.add(Ir.map(m).get("name") instanceof String s ? s : null);
		}

		ModuleOutcome outcome = module(target, toolchain, build, irHash, params, labels, true);
		hit[0] = outcome.hit;
		List<Map<String, Object>> refusals = outcome.module != null ? outcome.module.refusals() : List.of();
		if (outcome.failure != null) {
			diagnostics.add(new Finding(Diagnostic.Severity.WARNING, "VI000", "vecdsl.toolchain.generation",
					Diagnostic.Source.PLANNER, "the toolchain could not generate the Java module of the program for "
							+ target + ", so no statement can be planned or executed: " + outcome.failure));
		}

		Map<String, Object> spans = Ir.map(ir.get("spans")) == null ? Map.of() : Ir.map(ir.get("spans"));
		List<Ir.SecretLiteral> secrets = Ir.secretLiterals(program);
		Map<String, Map<String, Object>> declared = Ir.collections(program);
		List<Stmt> statements = new ArrayList<>();
		for (int number = 0; number < methods.size(); number++) {
			Map<String, Object> method = Ir.map(methods.get(number));
			Map<String, Object> explained = Ir.map(listed.get(number));
			String base = "/methods/" + number;
			Map<String, Object> span = Ir.map(spans.get(base));
			Diagnostic.SourceRange statementRange = span != null ? positions.span(span) : null;
			String label = labels.get(number);
			List<ProvenanceEntry> provenance = new ArrayList<>();
			List<Boolean> pendingFlags = new ArrayList<>();
			for (Object c : Ir.list(explained.get("constructs"))) {
				Map<String, Object> construct = Ir.map(c);
				List<Object> vendorRows = Ir.list(construct.get("vendors"));
				Map<String, Object> cell = vendorRows.isEmpty() ? Map.of() : Ir.map(vendorRows.get(0));
				String constructId = String.valueOf(construct.get("construct"));
				Object rowName = cell.get("row");
				String rowKey = rowName == null || "".equals(rowName) ? constructId : String.valueOf(rowName);
				CoverageIndex.Row row = index.byConstruct.get(rowKey);
				if (row == null) {
					throw Errors.internal("the coverage index of " + target + " has no row " + constructId);
				}
				String pointer = pointer(method, base, constructId);
				Map<String, Object> entrySpan = Ir.map(spans.get(pointer));
				CoverageRow coverageRow = index.row(row);
				String status = cell.get("status") == null ? row.status() : String.valueOf(cell.get("status"));
				provenance.add(new ProvenanceEntry(constructId, pointer,
						entrySpan != null ? positions.span(entrySpan) : statementRange, CoverageIndex.status(status),
						CoverageIndex.pending(row.pending()), row.reason(), row.reference(), coverageRow.calls(),
						coverageRow));
				pendingFlags.add(Boolean.TRUE.equals(cell.get("generationPending")));
			}
			List<Finding> findings = new ArrayList<>();
			for (Finding diagnostic : diagnostics) {
				// by offset, not by line: the text the toolchain prints from an IR document holds the whole program
				// on one line, so every statement's line range would contain every diagnostic
				if (diagnostic.range != null && statementRange != null && diagnostic.statementIndex == null
						&& statementRange.offset() <= diagnostic.range.offset()
						&& diagnostic.range.offset() <= statementRange.offset() + statementRange.length()) {
					diagnostic.statement(number, label);
					if ("VC001".equals(diagnostic.code)) {
						attributeCoverage(diagnostic, provenance, target);
					}
					findings.add(diagnostic);
				}
			}
			List<Finding> added = new ArrayList<>();
			for (int i = 0; i < provenance.size(); i++) {
				ProvenanceEntry entry = provenance.get(i);
				if (pendingFlags.get(i) && added.stream()
						.noneMatch(d -> "VC002".equals(d.code) && Objects.equals(d.construct, entry.construct()))) {
					added.add(new Finding(Diagnostic.Severity.WARNING, "VC002", "VC002", Diagnostic.Source.COVERAGE,
							entry.construct() + " is supported by " + target + ", and its generation is pending")
							.statement(number, label)
							.at(entry.construct(), entry.irPath(), entry.range(), entry.coverage()));
				}
			}
			for (Map<String, Object> refusal : refusals) {
				if (refusal.get("index") instanceof Number n && n.intValue() == number) {
					added.add(new Finding(Diagnostic.Severity.WARNING, "VC003", String.valueOf(refusal.get("feature")),
							Diagnostic.Source.PLANNER, String.valueOf(refusal.get("message"))).statement(number, label)
							.at(String.valueOf(explained.get("statement")), base, statementRange, null));
				}
			}
			if (policy != ConcealedPolicy.ALLOW) {
				for (ProvenanceEntry entry : provenance) {
					if (entry.status() == CoverageRow.Status.CONCEALED && added.stream()
							.noneMatch(d -> "VC006".equals(d.code) && Objects.equals(d.construct, entry.construct()))) {
						String verb = policy == ConcealedPolicy.DENY ? "refused" : "allowed with a warning";
						added.add(new Finding(Diagnostic.Severity.WARNING, "VC006", "VC006",
								Diagnostic.Source.COVERAGE,
								entry.construct() + " is concealed on " + target + " and " + verb + " by the policy "
										+ policy.name().toLowerCase(java.util.Locale.ROOT))
								.statement(number, label)
								.at(entry.construct(), entry.irPath(), entry.range(), entry.coverage()));
					}
				}
			}
			for (Ir.SecretLiteral secret : secrets) {
				if (secret.statement() == number) {
					Map<String, Object> spanOf = Ir.map(spans.get(secret.pointer()));
					added.add(new Finding(Diagnostic.Severity.WARNING, "VN002", "VN002", Diagnostic.Source.PLANNER,
							"a string literal in " + secret.attribute() + " of connection " + secret.connection()
									+ ": credentials are never read from program text; use env(...)")
							.statement(number, label).at("Concept Connection", secret.pointer(),
									spanOf != null ? positions.span(spanOf) : statementRange, null));
				}
			}
			diagnostics.addAll(added);
			findings.addAll(added);
			List<Diagnostic> frozenFindings = new ArrayList<>();
			for (Finding f : findings) {
				frozenFindings.add(f.freeze());
			}
			StatementInfo info = new StatementInfo(number, label, String.valueOf(explained.get("statement")),
					Ir.kind(method), List.copyOf(Ir.slots(method, "param")), List.copyOf(frozenFindings),
					List.copyOf(provenance));
			statements.add(new Stmt(info, method, scoreInfo(method), columns(declared, method),
					Ir.slots(method, "env"), List.copyOf(pendingFlags)));
		}
		List<ParameterInfo> parameters = new ArrayList<>();
		for (Object p : Ir.list(program.get("parameters"))) {
			Map<String, Object> parameter = Ir.map(p);
			Object defaultValue = parameter.get("defaultValue");
			parameters.add(new ParameterInfo(String.valueOf(parameter.get("name")),
					paramType(String.valueOf(parameter.get("type"))), defaultValue != null,
					defaultValue != null ? Ir.literal(defaultValue) : null));
		}
		return new Prepared(target, text, ir, irHash, Finding.freeze(diagnostics), List.copyOf(statements),
				List.copyOf(parameters), outcome.module, policy, toolchain, build, hit[0]);
	}

	static Diagnostic.Severity severity(String value) {
		return switch (value) {
		case "warning" -> Diagnostic.Severity.WARNING;
		case "information", "info" -> Diagnostic.Severity.INFORMATION;
		default -> Diagnostic.Severity.ERROR;
		};
	}

	static ParameterInfo.ParamType paramType(String value) {
		return ParameterInfo.ParamType.valueOf(value.toUpperCase(java.util.Locale.ROOT));
	}

	static String paramTypeName(ParameterInfo.ParamType type) {
		return type.name().toLowerCase(java.util.Locale.ROOT);
	}

	private static final Pattern IR_REFERENCE = Pattern.compile(
			"IR reference '([^']*)' does not name exactly one (\\w+) \\((\\d+) candidates\\)");

	/**
	 * An IR document whose reference names no target (or several) is refused by the toolchain's IR reader with
	 * JSON-RPC -32602 before validation. For text the same program is the linking error VV001; report it so, with the
	 * validator's message, until the toolchain reports it as a diagnostic itself. The
	 * Python core's {@code _ir_linking}, message for message.
	 */
	static Finding irLinking(VdbcException error) {
		Matcher match = IR_REFERENCE.matcher(String.valueOf(error.getMessage()));
		if (!match.find()) {
			return null;
		}
		String name = match.group(1);
		String type = match.group(2);
		String count = match.group(3);
		String message = "0".equals(count) ? "Couldn't resolve reference to " + type + " '" + name + "'."
				: "The reference to " + type + " '" + name + "' names " + count + " targets.";
		return new Finding(Diagnostic.Severity.ERROR, "VV001", LINKING, Diagnostic.Source.VALIDATOR, message);
	}

	/** The JSON pointer of the object a construct id names inside a statement. */
	static String pointer(Map<String, Object> method, String base, String construct) {
		if (construct.startsWith("Method ")) {
			return base;
		}
		if (construct.contains(" ")) {
			String found = Ir.firstPointer(method, base, construct.split(" ", 2)[1]);
			return found != null ? found : base;
		}
		String feature = construct.contains(".") ? construct.split("\\.", 2)[1] : "";
		return method.containsKey(feature) ? base + "/" + feature : base;
	}

	static void attributeCoverage(Finding diagnostic, List<ProvenanceEntry> provenance, String target) {
		String prefix = "unsupported on " + target + ": ";
		String reason = diagnostic.message.startsWith(prefix) ? diagnostic.message.substring(prefix.length())
				: diagnostic.message;
		List<ProvenanceEntry> candidates = provenance.stream()
				.filter(e -> e.status() == CoverageRow.Status.UNSUPPORTED).toList();
		ProvenanceEntry chosen = null;
		for (ProvenanceEntry e : candidates) {
			if ((e.reason() == null ? "" : e.reason()).equals(reason)) {
				chosen = e;
				break;
			}
		}
		if (chosen == null) {
			for (ProvenanceEntry e : candidates) {
				if (reason.startsWith(rstrip(e.reason() == null ? "" : e.reason(), ". "))) {
					chosen = e;
					break;
				}
			}
		}
		if (chosen == null && candidates.size() == 1) {
			chosen = candidates.get(0);
		}
		if (chosen != null) {
			diagnostic.construct = chosen.construct();
			diagnostic.coverage = chosen.coverage();
			diagnostic.irPath = chosen.irPath();
		}
	}

	private static String rstrip(String text, String characters) {
		int end = text.length();
		while (end > 0 && characters.indexOf(text.charAt(end - 1)) >= 0) {
			end--;
		}
		return text.substring(0, end);
	}

	/** The outcome of getting the generated module: the module or null, the cache hit, a generation failure. */
	record ModuleOutcome(ModuleCache.Module module, String hit, String failure) {
	}

	/**
	 * The generated module of the program for the target and Java: from the cache, an ahead-of-time directory, or the
	 * toolchain's generator (then stored in the cache). With useCache false the generator is asked even when the key
	 * is cached or in the ahead-of-time directory.
	 */
	@SuppressWarnings("unchecked")
	static ModuleOutcome module(String target, String toolchain, String build, String irHash,
			Map<String, Object> params, List<String> labels, boolean useCache) {
		ModuleCache.Key key = new ModuleCache.Key(irHash, target, HOST, toolchain, build);
		Path cacheDir = Core.cacheDir();
		ModuleCache.Module cached = useCache ? ModuleCache.lookup(cacheDir, key) : null;
		if (cached != null) {
			return new ModuleOutcome(cached, "cache.hit", null);
		}
		if (Core.aotDir() != null && useCache) {
			ModuleCache.Module found = ModuleCache.lookupAot(Core.aotDir(), key, target, labels);
			if (found != null) {
				return new ModuleOutcome(found, "cache.aot", null);
			}
		}
		Core.fixOptions();
		Map<String, Object> request = new LinkedHashMap<>(params);
		request.put("host", HOST);
		request.put("generate", true);
		Map<String, Object> answer;
		try {
			answer = ToolchainBridge.BRIDGE.request("prepare", request, Deadline.prepareEnd());
		} catch (ToolchainBridge.Failure failure) {
			if (failure.rpcCode() != null && failure.rpcCode() == TOOLCHAIN_STEP_FAILED) {
				return new ModuleOutcome(null, "cache.none", failure.getMessage());
			}
			throw toolchainError(failure);
		}
		Map<String, Object> generated = Ir.map(answer.get("module"));
		if (generated == null) {
			throw Errors.internal("the toolchain generated no module for an admitted program");
		}
		List<Map<String, Object>> refusals = new ArrayList<>();
		for (Object r : Ir.list(answer.get("refusals"))) {
			refusals.add((Map<String, Object>) r);
		}
		List<Object> files = Ir.list(generated.get("files"));
		Map<String, Object> manifest = Ir.map(generated.get("manifest")) == null ? new LinkedHashMap<>()
				: Ir.map(generated.get("manifest"));
		if (!irHash.equals(manifest.get("irHash"))) {
			throw Errors.internal("the generated module's manifest names another IR hash");
		}
		try {
			return new ModuleOutcome(ModuleCache.store(cacheDir, key, files, manifest, refusals), "cache.miss", null);
		} catch (IOException | RuntimeException e) {
			try {
				Path fallback = Files.createDirectories(
						Path.of(System.getProperty("java.io.tmpdir"), "vecdsl-modules"));
				return new ModuleOutcome(ModuleCache.store(fallback, key, files, manifest, refusals), "cache.miss",
						null);
			} catch (IOException again) {
				throw Errors.internal("the module cache cannot be written: " + again.getMessage(), "vecdsl.core.cache",
						again);
			}
		}
	}

	static ResultSet.ScoreInfo scoreInfo(Map<String, Object> method) {
		Map<String, Object> norm = Ir.map(method.get("$norm"));
		if (norm == null || !norm.containsKey("score")) {
			return null;
		}
		Map<String, Object> score = Ir.map(norm.get("score")) == null ? Map.of() : Ir.map(norm.get("score"));
		Object bounds = score.get("range");
		Object form = score.get("form");
		String formName = "similarity".equals(form) || "native".equals(form) ? (String) form : null;
		Double low = null;
		Double high = null;
		boolean bounded = false;
		if (bounds instanceof List<?> range && range.size() == 2) {
			bounded = true;
			low = range.get(0) instanceof Number n ? n.doubleValue() : null;
			high = range.get(1) instanceof Number n ? n.doubleValue() : null;
		}
		Object higher = score.get("higherIsBetter");
		Object metric = norm.get("metric");
		return new ResultSet.ScoreInfo(formName, higher instanceof Boolean b ? b : null, low, high, bounded,
				metric == null ? null : String.valueOf(metric));
	}

	static List<ResultSet.ColumnInfo> columns(Map<String, Map<String, Object>> declared, Map<String, Object> method) {
		Map<String, Object> output = Ir.map(method.get("output"));
		if (output == null) {
			return List.of();
		}
		Object collectionName = method.get("collection");
		Map<String, Object> collection = collectionName != null ? declared.get(String.valueOf(collectionName)) : null;
		Map<String, String> types = new LinkedHashMap<>();
		if (collection != null) {
			for (Object f : Ir.list(collection.get("fields"))) {
				Map<String, Object> field = Ir.map(f);
				if (field != null && field.get("name") instanceof String name) {
					types.put(name, String.valueOf(field.get("type")));
				}
			}
		}
		List<ResultSet.ColumnInfo> columns = new ArrayList<>();
		if (Boolean.TRUE.equals(output.get("allFields"))) {
			types.forEach((name, kind) -> columns.add(new ResultSet.ColumnInfo(name, kind)));
			return List.copyOf(columns);
		}
		for (Object qualified : Ir.list(output.get("fields"))) {
			String text = String.valueOf(qualified);
			String name = text.contains(".") ? text.substring(text.indexOf('.') + 1) : text;
			columns.add(new ResultSet.ColumnInfo(name, types.getOrDefault(name, "unknown")));
		}
		return List.copyOf(columns);
	}

	static StatementResult.Kind kindOf(Map<String, Object> method) {
		return Ir.kind(method);
	}
}
