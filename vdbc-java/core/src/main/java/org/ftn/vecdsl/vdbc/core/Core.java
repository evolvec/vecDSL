/*
 * VDBC 0.1 core for Java (io.github.evolvec.vecdsl:vecdsl-driver). Apache-2.0.
 */
package org.ftn.vecdsl.vdbc.core;

import java.nio.file.Path;
import java.util.ArrayList;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.Objects;
import java.util.TreeMap;

import org.ftn.vecdsl.vdbc.CoverageRow;
import org.ftn.vecdsl.vdbc.Diagnostic;
import org.ftn.vecdsl.vdbc.ProvenanceEntry;
import org.ftn.vecdsl.vdbc.Registry;
import org.ftn.vecdsl.vdbc.StatementInfo;
import org.ftn.vecdsl.vdbc.VdbcException;

/**
 * Process-wide state of the core: versions, the core options (fixed on first use, SPEC 6.1, item 6), the check of the
 * toolchain's {@code initialize} answer (SPEC 5, item 6; D20, D21) and the host check (SPEC 5, item 7; D18).
 */
public final class Core {

	private Core() {
	}

	public static final String VDBC_VERSION = "0.1";
	public static final String CORE_VERSION = "0.1.0";
	public static final String VECDSL_RANGE = ">=1.0,<2.0";
	static final String IR_VERSION = "1.0";
	public static final int MIN_JAVA = 21;

	/** The IR version the toolchain writes, once its initialize answer was accepted. */
	static volatile String toolchainIr;

	private static Registry.CoreOptions options = Registry.CoreOptions.DEFAULT;
	private static boolean fixed;

	static {
		checkHost(Integer.getInteger("vecdsl.host.feature", Runtime.version().feature()));
		ToolchainBridge.BRIDGE.setValidator(Core::validateToolchain);
		ToolchainBridge.BRIDGE.onEvent((name, data) -> {
			Events.Builder b = new Events.Builder(name, "");
			Object pid = data.get("pid");
			b.size = pid instanceof Number n ? n.longValue() : null;
			Events.emit(List.of(), b);
		});
	}

	/** Forces the class initialization (the host check, the toolchain validator). */
	static void init() {
		// the static initializer does the work
	}

	/**
	 * Refuses a host below Java 21. A JVM older than 21 cannot load the core's classes at all (class file version 65);
	 * this guard gives the message that names the minimum where the classes do load (the system property
	 * vecdsl.host.feature simulates an older feature version for the TCK's T-HOST-1, as the Python adapter sets
	 * sys.version_info).
	 */
	static void checkHost(int feature) {
		if (feature < MIN_JAVA) {
			throw new UnsupportedOperationException("the VDBC core for Java needs Java " + MIN_JAVA
					+ " or later (SPEC 5, item 7); this is Java " + feature);
		}
	}

	/** The host runtime version (SPEC 6.3, item 11). */
	/**
	 * The result kind of the IR node of a statement by the table of SPEC 6.5, what {@code Spi.kindOf} answers a
	 * driver (D40). Not API: drivers call {@code org.ftn.vecdsl.vdbc.spi.Spi.kindOf}.
	 */
	public static org.ftn.vecdsl.vdbc.StatementResult.Kind kindOf(java.util.Map<String, Object> node) {
		return Ir.kind(node);
	}

	public static String hostVersion() {
		return System.getProperty("java.version");
	}

	static synchronized void configure(Registry.CoreOptions given) {
		Registry.CoreOptions value = given == null ? Registry.CoreOptions.DEFAULT : given;
		if (fixed) {
			if (!Objects.equals(value, options)) {
				throw Errors.internal("core options are fixed on first use; this call names different values",
						"VI000", null);
			}
			return;
		}
		options = value;
		fixed = true;
	}

	static synchronized void fixOptions() {
		fixed = true;
	}

	static synchronized Registry.CoreOptions options() {
		return options;
	}

	static Path cacheDir() {
		Path dir = options().cacheDir();
		return dir != null ? dir : ModuleCache.defaultDir();
	}

	static Path aotDir() {
		return options().aotDir();
	}

	/** Refuses a toolchain outside the core's range or with another coverage index (D20, D21). */
	static void validateToolchain(Map<String, Object> answer) {
		String language = String.valueOf(answer.get("language"));
		if (!Pipeline.inRange(language)) {
			throw new ToolchainBridge.Failure("the toolchain implements vecDSL " + language
					+ ", outside the core's range " + VECDSL_RANGE, "vecdsl.toolchain.version", null, null);
		}
		List<String> writes = new ArrayList<>();
		Map<String, Object> ir = Ir.map(answer.get("ir"));
		if (ir != null) {
			for (Object w : Ir.list(ir.get("writes"))) {
				writes.add(String.valueOf(w));
			}
		}
		List<String> readable = writes.stream().filter(Pipeline::inRange).toList();
		if (readable.isEmpty()) {
			throw new ToolchainBridge.Failure("the toolchain writes IR " + writes + ", the core reads IR " + VECDSL_RANGE,
					"vecdsl.toolchain.version", null, null);
		}
		Map<String, String> served = new TreeMap<>();
		for (Object t : Ir.list(answer.get("targets"))) {
			Map<String, Object> target = Ir.map(t);
			served.put(String.valueOf(target.get("id")), String.valueOf(target.get("coverageSha256")));
		}
		List<String> shipped = CoverageIndex.vendors();
		if (!new ArrayList<>(served.keySet()).equals(shipped)) {
			throw new ToolchainBridge.Failure("the toolchain serves the targets " + served.keySet()
					+ ", the core ships indexes for " + shipped, "vecdsl.toolchain.coverage", null, null);
		}
		List<String> differ = new ArrayList<>();
		for (String vendor : shipped) {
			if (!CoverageIndex.sums().get(vendor).equals(served.get(vendor))) {
				differ.add(vendor);
			}
		}
		if (!differ.isEmpty()) {
			throw new ToolchainBridge.Failure("the coverage index of the toolchain differs from the core's (SHA-256) for "
					+ String.join(", ", differ), "vecdsl.toolchain.coverage", null, null);
		}
		String best = readable.get(0);
		for (String w : readable) {
			if (compare(w, best) > 0) {
				best = w;
			}
		}
		toolchainIr = best;
	}

	private static int compare(String a, String b) {
		String[] x = a.split("\\.");
		String[] y = b.split("\\.");
		int major = Integer.compare(Integer.parseInt(x[0]), Integer.parseInt(y[0]));
		return major != 0 ? major : Integer.compare(Integer.parseInt(x[1]), Integer.parseInt(y[1]));
	}

	/** Python's repr of a string, as the messages of the Python core quote names. */
	static String repr(String value) {
		if (value == null) {
			return "None";
		}
		return value.contains("'") && !value.contains("\"") ? "\"" + value + "\"" : "'" + value.replace("'", "\\'") + "'";
	}

	/** The fields of an error event: the code, the transient flag, a vendor error's type and code, never its message. */
	static Events.Builder errorFields(Events.Builder b, VdbcException error) {
		b.codes = List.of(error.getCode());
		b.transientFailure = error.isTransient();
		for (Diagnostic d : error.getDiagnostics()) {
			if (d.vendor() != null) {
				b.vendorErrorType = d.vendor().exceptionType();
				b.vendorErrorCode = d.vendor().code() == null || d.vendor().code().isEmpty() ? null : d.vendor().code();
				break;
			}
		}
		return b;
	}

	/** The statement part of a statement.end event (SPEC 13, item 1): label, construct, kind, provenance, calls. */
	static Events.Builder statementFields(Events.Builder b, StatementInfo info) {
		int nativeCount = 0;
		int concealed = 0;
		List<String> calls = new ArrayList<>();
		for (ProvenanceEntry entry : info.provenance()) {
			if (entry.status() == CoverageRow.Status.NATIVE) {
				nativeCount++;
			} else if (entry.status() == CoverageRow.Status.CONCEALED) {
				concealed++;
			}
			String call = entry.calls() == null ? null : entry.calls().get("java");
			if (call != null && !call.isEmpty() && !calls.contains(call)) {
				calls.add(call);
			}
		}
		b.statementIndex = info.index();
		b.label = info.label();
		b.construct = info.construct();
		b.kind = info.kind();
		Map<String, Integer> provenance = new LinkedHashMap<>();
		provenance.put("native", nativeCount);
		provenance.put("concealed", concealed);
		b.provenance = provenance;
		b.calls = calls;
		return b;
	}
}
