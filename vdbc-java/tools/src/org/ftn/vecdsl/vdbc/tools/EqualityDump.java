/*
 * The Java half of the Python-Java prepare equality (vdbc-java/tools/equality.py). Apache-2.0.
 */
package org.ftn.vecdsl.vdbc.tools;

import java.lang.management.ManagementFactory;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.ArrayList;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Locale;
import java.util.Map;

import org.ftn.vecdsl.vdbc.CoverageRow;
import org.ftn.vecdsl.vdbc.Diagnostic;
import org.ftn.vecdsl.vdbc.ParameterInfo;
import org.ftn.vecdsl.vdbc.ProvenanceEntry;
import org.ftn.vecdsl.vdbc.Registry;
import org.ftn.vecdsl.vdbc.StatementInfo;
import org.ftn.vecdsl.vdbc.VdbcException;
import org.ftn.vecdsl.vdbc.core.ConnectionImpl;
import org.ftn.vecdsl.vdbc.core.CoreRegistry;
import org.ftn.vecdsl.vdbc.core.Json;
import org.ftn.vecdsl.vdbc.core.PreparedImpl;
import org.ftn.vecdsl.vdbc.core.Projections;
import org.ftn.vecdsl.vdbc.core.ToolchainBridge;

/**
 * Prepares every case of a cases file ({"cases": [{"id", "target", "text"}]}) on a level-Core connection of the Java
 * core and writes what it observed in the host-neutral form of equality.py: the rejection, the IR hash, every
 * diagnostic (all fields), the statements with their findings and provenance, the parameters. Also the start times:
 * the first prepare (injector creation included), a warm prepare of the same text (a cache hit) and of a new text.
 *
 * <pre>
 * java -cp core.jar:vecdsl-cli.jar:tools EqualityDump cases.json out.json cacheDir
 * </pre>
 */
public final class EqualityDump {

	private EqualityDump() {
	}

	static String lower(Enum<?> value) {
		return value == null ? null : value.name().toLowerCase(Locale.ROOT);
	}

	static Object range(Diagnostic.SourceRange r) {
		return r == null ? null : List.of(r.offset(), r.length(), r.line(), r.column(), r.endLine(), r.endColumn());
	}

	static Object coverage(CoverageRow row) {
		return row == null ? null
				: List.of(row.vendor(), row.construct(), Projections.status(row.status()), lower(row.pending()),
						row.indexSha256());
	}

	static Map<String, Object> diagnostic(Diagnostic d) {
		Map<String, Object> v = new LinkedHashMap<>();
		v.put("severity", lower(d.severity()));
		v.put("code", d.code());
		v.put("detail", d.detail());
		v.put("source", lower(d.source()));
		v.put("message", d.message());
		v.put("statementIndex", d.statementIndex());
		v.put("statementLabel", d.statementLabel());
		v.put("construct", d.construct());
		v.put("irPath", d.irPath());
		v.put("range", range(d.range()));
		v.put("coverage", coverage(d.coverage()));
		return v;
	}

	static Map<String, Object> observe(PreparedImpl p) {
		Map<String, Object> v = new LinkedHashMap<>();
		v.put("ok", true);
		v.put("error", null);
		v.put("irHash", p.irHash());
		List<Object> diagnostics = new ArrayList<>();
		for (Diagnostic d : p.diagnostics()) {
			diagnostics.add(diagnostic(d));
		}
		v.put("diagnostics", diagnostics);
		List<Object> statements = new ArrayList<>();
		for (StatementInfo s : p.statements()) {
			Map<String, Object> st = new LinkedHashMap<>();
			st.put("index", s.index());
			st.put("label", s.label());
			st.put("construct", s.construct());
			st.put("kind", s.kind().name());
			st.put("parameters", s.parameters());
			List<Object> findings = new ArrayList<>();
			for (Diagnostic d : s.findings()) {
				findings.add(diagnostic(d));
			}
			st.put("findings", findings);
			List<Object> provenance = new ArrayList<>();
			List<Boolean> pending = p.generationPending(s.index());
			for (int i = 0; i < s.provenance().size(); i++) {
				ProvenanceEntry e = s.provenance().get(i);
				List<Object> entry = new ArrayList<>();
				entry.add(e.construct());
				entry.add(e.irPath());
				entry.add(Projections.status(e.status()));
				entry.add(lower(e.pending()));
				entry.add(pending.get(i));
				entry.add(range(e.range()));
				entry.add(e.coverage().indexSha256());
				entry.add(e.reason());
				entry.add(e.calls().get("java") == null || e.calls().get("java").isEmpty() ? null : "java");
				provenance.add(entry);
			}
			st.put("provenance", provenance);
			statements.add(st);
		}
		v.put("statements", statements);
		List<Object> parameters = new ArrayList<>();
		for (ParameterInfo pi : p.parameters()) {
			parameters.add(List.of(pi.name(), lower(pi.type()), pi.hasDefault(), Json.write(pi.defaultValue())));
		}
		v.put("parameters", parameters);
		return v;
	}

	static Map<String, Object> rejected(VdbcException e) {
		Map<String, Object> v = new LinkedHashMap<>();
		v.put("ok", false);
		List<Object> diagnostics = new ArrayList<>();
		for (Diagnostic d : e.getDiagnostics()) {
			diagnostics.add(diagnostic(d));
		}
		Map<String, Object> error = new LinkedHashMap<>();
		error.put("code", e.getCode());
		error.put("message", e.getMessage());
		error.put("diagnostics", diagnostics);
		v.put("error", error);
		return v;
	}

	@SuppressWarnings("unchecked")
	public static void main(String[] args) throws Exception {
		java.io.PrintStream out = System.out;
		System.setOut(System.err);
		Map<String, Object> input = Json.parseObject(Files.readString(Path.of(args[0]), StandardCharsets.UTF_8));
		CoreRegistry registry = CoreRegistry.instance();
		registry.configure(new Registry.CoreOptions(Path.of(args[2]), null));
		Map<String, Object> result = new LinkedHashMap<>();
		Map<String, Object> results = new LinkedHashMap<>();
		Map<String, Object> times = new LinkedHashMap<>();
		List<Object> cases = (List<Object>) input.get("cases");
		long total = System.nanoTime();
		boolean first = true;
		for (Object item : cases) {
			Map<String, Object> c = (Map<String, Object>) item;
			String id = String.valueOf(c.get("id"));
			String target = String.valueOf(c.get("target"));
			String text = String.valueOf(c.get("text"));
			long begin = System.nanoTime();
			try (ConnectionImpl connection = registry.coreConnection(target, null)) {
				results.put(id, observe((PreparedImpl) connection.prepare(text)));
			} catch (VdbcException e) {
				results.put(id, rejected(e));
			}
			if (first) {
				times.put("firstPrepareMs", (System.nanoTime() - begin) / 1e6);
				times.put("injectorAndInitializeMs", ToolchainBridge.BRIDGE.startNanos() / 1e6);
				times.put("jvmUptimeAtFirstPrepareEndMs", (double) ManagementFactory.getRuntimeMXBean().getUptime());
				first = false;
			}
		}
		times.put("allCasesMs", (System.nanoTime() - total) / 1e6);
		times.put("cases", cases.size());
		// warm: the first case's text again (a cache hit) five times, and five new texts (a cache miss each)
		if (!cases.isEmpty()) {
			Map<String, Object> c = (Map<String, Object>) cases.get(0);
			List<Double> hits = new ArrayList<>();
			List<Double> misses = new ArrayList<>();
			for (int i = 0; i < 5; i++) {
				long begin = System.nanoTime();
				registry.prepare(String.valueOf(c.get("text")), String.valueOf(c.get("target")));
				hits.add((System.nanoTime() - begin) / 1e6);
				begin = System.nanoTime();
				registry.prepare(String.valueOf(c.get("text")).replaceFirst("script (\\w+)", "script $1Warm" + i),
						String.valueOf(c.get("target")));
				misses.add((System.nanoTime() - begin) / 1e6);
			}
			times.put("warmHitMs", hits);
			times.put("warmMissMs", misses);
		}
		result.put("host", "java");
		result.put("times", times);
		result.put("results", results);
		Files.writeString(Path.of(args[1]), Json.write(result), StandardCharsets.UTF_8);
		out.println("java: " + results.size() + " cases written to " + args[1]);
		System.exit(0);
	}
}
