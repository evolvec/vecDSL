/*
 * VDBC 0.1 core for Java (io.github.evolvec.vecdsl:vecdsl-driver). Apache-2.0.
 */
package org.ftn.vecdsl.vdbc.core;

import java.util.ArrayList;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.NoSuchElementException;
import java.util.Objects;

import org.ftn.vecdsl.vdbc.Capabilities;
import org.ftn.vecdsl.vdbc.Connection.ConcealedPolicy;
import org.ftn.vecdsl.vdbc.CoverageRow;
import org.ftn.vecdsl.vdbc.Diagnostic;
import org.ftn.vecdsl.vdbc.ParameterInfo;
import org.ftn.vecdsl.vdbc.PreparedProgram;
import org.ftn.vecdsl.vdbc.ProvenanceEntry;
import org.ftn.vecdsl.vdbc.ResultSet;
import org.ftn.vecdsl.vdbc.StatementInfo;

/**
 * A prepared program that can be inspected (SPEC 6.1, item 7; 6.4): the detached preparation's result and the base of
 * {@link StatementImpl}. The public methods beyond the API ({@link #irHash()}, {@link #scoreInfo(int)},
 * {@link #generationPending(int)}, {@link #moduleFolder()}) are the core's own views for tools and the TCK adapter.
 */
public class PreparedImpl implements PreparedProgram {

	final Pipeline.Prepared prepared;
	boolean closed;

	PreparedImpl(Pipeline.Prepared prepared) {
		this.prepared = prepared;
	}

	Pipeline.Prepared state() {
		if (closed) {
			throw Errors.state("VS000", "the prepared statement is closed");
		}
		return prepared;
	}

	@Override
	public String target() {
		return prepared.target;
	}

	@Override
	public String text() {
		return prepared.text;
	}

	@Override
	public List<Diagnostic> diagnostics() {
		return List.copyOf(state().diagnostics);
	}

	@Override
	public Map<String, Object> ir() {
		return Json.copy(state().ir);
	}

	/** The IR hash: the SHA-256 of the canonical JSON of the IR's program member, as the toolchain computed it. */
	public String irHash() {
		return state().irHash;
	}

	@Override
	public List<ParameterInfo> parameters() {
		return List.copyOf(state().parameters);
	}

	@Override
	public List<StatementInfo> statements() {
		List<StatementInfo> out = new ArrayList<>();
		for (Pipeline.Stmt s : state().statements) {
			out.add(s.info);
		}
		return out;
	}

	Pipeline.Stmt select(String label) {
		for (Pipeline.Stmt s : state().statements) {
			if (Objects.equals(s.info.label(), label)) {
				return s;
			}
		}
		throw new NoSuchElementException("the program has no statement labeled '" + label + "'");
	}

	Pipeline.Stmt select(int index) {
		List<Pipeline.Stmt> statements = state().statements;
		if (index >= 0 && index < statements.size()) {
			return statements.get(index);
		}
		throw new IndexOutOfBoundsException(
				"the program has no statement " + index + " (it has " + statements.size() + ")");
	}

	@Override
	public StatementInfo statement(String label) {
		return select(label).info;
	}

	@Override
	public StatementInfo statement(int index) {
		return select(index).info;
	}

	@Override
	public List<ResultSet.ColumnInfo> columns(String label) {
		return select(label).columns;
	}

	/** The statement's $norm.score and metric, or null for a statement without a score. */
	public ResultSet.ScoreInfo scoreInfo(int index) {
		return select(index).score;
	}

	/** Per provenance entry of the statement: whether its generation is pending for the target (VC002). */
	public List<Boolean> generationPending(int index) {
		return select(index).generationPending;
	}

	/** The folder of the generated module (the module cache or an ahead-of-time directory), or null. */
	public java.nio.file.Path moduleFolder() {
		return prepared.module == null ? null : prepared.module.folder();
	}

	/** The manifest of the generated module, or null. */
	public Map<String, Object> moduleManifest() {
		return prepared.module == null ? null : Json.copy(prepared.module.manifest());
	}

	/** Where the generated module came from: hit, miss, aot, or null when there is none. */
	public String cache() {
		return switch (prepared.cache) {
		case "cache.hit" -> "hit";
		case "cache.miss" -> "miss";
		case "cache.aot" -> "aot";
		default -> null;
		};
	}

	static boolean refuses(Diagnostic diagnostic, ConcealedPolicy policy) {
		String code = diagnostic.code();
		return "VC001".equals(code) || "VC002".equals(code) || "VC003".equals(code)
				|| ("VC006".equals(code) && policy == ConcealedPolicy.DENY);
	}

	@Override
	public Capabilities.ProgramReport report() {
		Pipeline.Prepared state = state();
		List<Capabilities.StatementReport> reports = new ArrayList<>();
		for (Pipeline.Stmt statement : state.statements) {
			StatementInfo info = statement.info;
			Map<String, List<CoverageRow>> split = new LinkedHashMap<>();
			for (String bucket : List.of("native", "concealed", "unsupported", "pending", "not-applicable")) {
				split.put(bucket, new ArrayList<>());
			}
			for (int i = 0; i < info.provenance().size(); i++) {
				ProvenanceEntry entry = info.provenance().get(i);
				String bucket = statement.generationPending.get(i) ? "pending"
						: CoverageIndex.statusName(entry.status());
				split.get(bucket).add(entry.coverage());
			}
			boolean runnable = info.findings().stream()
					.noneMatch(d -> refuses(d, state.policy) || d.severity() == Diagnostic.Severity.ERROR);
			reports.add(new Capabilities.StatementReport(info.index(), info.label(), info.construct(), runnable,
					List.copyOf(split.get("native")), List.copyOf(split.get("concealed")),
					List.copyOf(split.get("unsupported")), List.copyOf(split.get("pending")),
					List.copyOf(split.get("not-applicable")), info.findings()));
		}
		boolean runnable = reports.stream().allMatch(Capabilities.StatementReport::runnable)
				&& state.unplanned() == null
				&& state.diagnostics.stream().noneMatch(d -> d.severity() == Diagnostic.Severity.ERROR);
		return new Capabilities.ProgramReport(state.target, runnable, List.copyOf(state.diagnostics),
				List.copyOf(reports));
	}

	@Override
	public String toString() {
		return "<" + getClass().getSimpleName() + " target=" + prepared.target + " statements="
				+ prepared.statements.size() + ">";
	}
}
