package org.ftn.vecDSL.generator;

import java.util.ArrayList;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.function.Supplier;

import org.eclipse.emf.ecore.EObject;
import org.ftn.vecDSL.util.ModelUtil;
import org.ftn.vecDSL.vecDSL.Method;
import org.ftn.vecDSL.vecDSL.Script;

/**
 * Written search parameters a generator cannot apply on its target.
 * <p>
 * A generator that maps a statement but cannot give a written search parameter (a key of {@code params}, or a prefetch
 * stage's {@code weight} or {@code params}) a setting of its engine does not ignore it silently: it calls
 * {@link #note(List, EObject, String, String...)} or {@link #text(List, EObject, String, String)} where it decides so.
 * Both add the method note the printers render as before and report the parameter, with the reason, to the collector of
 * the generation running on the current thread ({@link #collect}); without one they only add the note. The toolchain
 * (vecdsl explain, the prepare of VDBC) turns each reported parameter into the status {@code concealed} of the
 * statement's {@code params}, {@code prefetches} or {@code legs} row for that statement and target, so that the concealed
 * policy of VDBC reports it as it reports a concealed row: in the provenance under {@code allow}, as VC006 under
 * {@code warn}, as a refusal under {@code deny}.
 */
public final class Concealments {

	/**
	 * A written parameter one statement does not apply on one vendor: the top-level statement and its 0-based index, the
	 * vendor, the class that holds the parameter (SearchParams or Prefetch), the parameter as the language writes it
	 * (candidates, scan-budget, timeout, ...), the object that holds it and the reason.
	 */
	public record Concealment(Method statement, int index, String vendor, String holder, String parameter,
			EObject host, String reason) {

		/** "timeout (DuckDB has no statement timeout)". */
		public String describe() {
			return parameter + " (" + reason + ")";
		}
	}

	/** The surface keyword of each SearchParams and Prefetch feature a generator can conceal. */
	private static final Map<String, String> KEYWORDS = Map.ofEntries(Map.entry("targetRecall", "target-recall"),
			Map.entry("candidatePool", "candidates"), Map.entry("probes", "probes"),
			Map.entry("scanBudget", "scan-budget"), Map.entry("timeoutMillis", "timeout"),
			Map.entry("oversampling", "oversampling"), Map.entry("rescore", "rescore"),
			Map.entry("filterStrategy", "filter-strategy"), Map.entry("exhaustive", "exhaustive"),
			Map.entry("weight", "weight"), Map.entry("params", "params"), Map.entry("groupBy", "group-by"),
			Map.entry("fusion", "fusion"));

	private static final ThreadLocal<Concealments> CURRENT = new ThreadLocal<>();

	private final Map<String, Concealment> reported = new LinkedHashMap<>();

	private Concealments() {
	}

	/** The result of a generation and the parameters its generators concealed. */
	public record Collected<T>(T result, List<Concealment> concealments) {
	}

	/** Runs a generation with a new collector bound to the current thread. */
	public static <T> Collected<T> collect(Supplier<T> generation) {
		Concealments previous = CURRENT.get();
		Concealments collector = new Concealments();
		CURRENT.set(collector);
		try {
			T result = generation.get();
			return new Collected<>(result, List.copyOf(collector.reported.values()));
		} finally {
			if (previous == null) {
				CURRENT.remove();
			} else {
				CURRENT.set(previous);
			}
		}
	}

	/**
	 * Each written feature of the host that the generator does not apply: the note "feature on Class" for the printers
	 * and a reported concealment with the reason.
	 */
	public static void note(List<String> notes, EObject host, String reason, String... features) {
		for (String feature : features) {
			if (ModelUtil.written(host, feature)) {
				notes.add(feature + " on " + host.eClass().getName());
				report(host, feature, reason);
			}
		}
	}

	/** One written feature the generator does not apply, with the note text the printers show; the text is the reason. */
	public static void text(List<String> notes, EObject host, String feature, String text) {
		notes.add(text);
		report(host, feature, text);
	}

	/**
	 * A written feature the generator applies with a different meaning than the language's, reported to the concealed
	 * policy without a method note (the generated code has no "Ignored" to say): LanceDB's {@code family hnsw}, which is
	 * scalar-quantized, a group-by whose groups come from the nearest records only, and Milvus's {@code relative_score}.
	 */
	public static void concealed(EObject host, String feature, String reason) {
		report(host, feature, reason);
	}

	/** The keyword the language writes for a feature, or the feature's name. */
	public static String keyword(String feature) {
		return KEYWORDS.getOrDefault(feature, feature);
	}

	/** Whether a feature name is one this class reports (a SearchParams key or a stage's weight or params). */
	public static boolean reportable(String feature) {
		return KEYWORDS.containsKey(feature);
	}

	private static void report(EObject host, String feature, String reason) {
		Concealments collector = CURRENT.get();
		if (collector == null) {
			return;
		}
		Method statement = statement(host);
		String vendor = Refusals.currentVendor();
		if (statement == null || vendor == null) {
			return;
		}
		int index = statement.eContainer() instanceof Script script ? script.getMethods().indexOf(statement) : -1;
		Concealment concealment = new Concealment(statement, index, vendor, host.eClass().getName(), keyword(feature),
				host, reason);
		// one entry per statement, holder object and parameter: a generator may decide twice for one search
		collector.reported.putIfAbsent(vendor + "\u0000" + index + "\u0000" + System.identityHashCode(host) + "\u0000"
				+ concealment.parameter(), concealment);
	}

	/** The top-level statement that contains the object (the object itself when it is one). */
	static Method statement(EObject object) {
		for (EObject current = object; current != null; current = current.eContainer()) {
			if (current instanceof Method method && method.eContainer() instanceof Script) {
				return method;
			}
		}
		return null;
	}

	/** The reported parameters of a list by statement index, in report order. */
	public static Map<Integer, List<Concealment>> byStatement(List<Concealment> concealments) {
		Map<Integer, List<Concealment>> result = new LinkedHashMap<>();
		for (Concealment concealment : concealments) {
			result.computeIfAbsent(concealment.index(), key -> new ArrayList<>()).add(concealment);
		}
		return result;
	}
}
