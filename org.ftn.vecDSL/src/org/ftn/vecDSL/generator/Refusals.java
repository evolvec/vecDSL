package org.ftn.vecDSL.generator;

import java.util.ArrayList;
import java.util.Comparator;
import java.util.HashMap;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.function.Supplier;

import org.ftn.vecDSL.generator.code.Program;
import org.ftn.vecDSL.generator.code.Syntax;
import org.ftn.vecDSL.vecDSL.Method;
import org.ftn.vecDSL.vecDSL.Script;

/**
 * The generator's refusals: one record per refusal call the generators write, produced where the refusal is decided.
 * <p>
 * A generator refuses a statement it cannot map for its target by giving the statement's method a body that calls the
 * runtime's refusal function with the vendor id and the feature as string literals ({@code Code.Fail}); the call raises
 * {@code <feature> is not supported for target <vendor>} when the method runs. Two kinds of site decide a refusal:
 * <ul>
 * <li>each vendor's {@code Statements.methods}, when mapping a statement raises {@code Unsupported}: the statement's
 * method becomes a refusal in every host language ({@link #refused(Method, String)});</li>
 * <li>a host printer that cannot write a method the mapping produced (Milvus refuses some constructs in one host
 * only): the method becomes a refusal in that host ({@link #refused(String, String, String)}), attributed to the
 * statement that owns the method ({@link #owns(Method, List)}).</li>
 * </ul>
 * The sites report to the collector of the generation running on the current thread ({@link #collect}); without one
 * they do nothing, so the Eclipse builder and {@code vecdsl gen} generate exactly as before. {@link VecDSLGenerator}
 * names the vendor whose generator runs ({@link #vendor(String)}).
 * <p>
 * Each record carries the file and line of its call. The printers write the call as {@code unsupported(} followed by
 * the vendor and the feature quoted by {@link Syntax#quote} and a closing parenthesis, the same in Python, TypeScript
 * and Java; {@link #records(Map)} finds that text in the files of the vendor's host folder in write order, the program
 * file first, and gives the n-th record with a given call text, in statement order, the n-th occurrence.
 */
public final class Refusals {

	/** The host folders the vendor generators write under {@code <vendor>/}. */
	public static final List<String> HOSTS = List.of("python", "typescript", "java");

	/**
	 * One refusal call in the generated code: the top-level statement it belongs to and its 0-based index in the
	 * script, the vendor, the host language, the refused feature, the file (path under gen's output folder) and the
	 * 1-based line of the call.
	 */
	public record Refusal(Method statement, int index, String vendor, String host, String feature, String path,
			int line) {

		/** The message the refusal raises at run time. */
		public String message() {
			return feature + " is not supported for target " + vendor;
		}
	}

	/** A refusal as a site reports it; host null for a statement refused in every host. */
	private record Reported(Method statement, String vendor, String host, String feature, int sequence) {
	}

	private static final ThreadLocal<Refusals> CURRENT = new ThreadLocal<>();

	private final List<Reported> reported = new ArrayList<>();
	private final Map<String, Map<String, Method>> owners = new HashMap<>();
	private String vendor;

	private Refusals() {
	}

	/**
	 * Runs a generation with a new collector bound to the current thread and returns its result with the collector,
	 * whose {@link #records(Map)} then gives the refusals in the files the generation wrote.
	 */
	public static <T> Collected<T> collect(Supplier<T> generation) {
		Refusals previous = CURRENT.get();
		Refusals collector = new Refusals();
		CURRENT.set(collector);
		try {
			return new Collected<>(generation.get(), collector);
		} finally {
			if (previous == null) {
				CURRENT.remove();
			} else {
				CURRENT.set(previous);
			}
		}
	}

	/** The result of a generation and the collector its sites reported to. */
	public record Collected<T>(T result, Refusals refusals) {
	}

	/** The vendor whose generator runs next on this thread. */
	public static void vendor(String vendor) {
		Refusals collector = CURRENT.get();
		if (collector != null) {
			collector.vendor = vendor;
		}
	}

	/** The vendor whose generator runs on this thread under a collector, or null ({@link Concealments} reads it). */
	static String currentVendor() {
		Refusals collector = CURRENT.get();
		return collector == null ? null : collector.vendor;
	}

	/** A statement the current vendor cannot map: its method is a refusal of the feature in every host. */
	public static void refused(Method statement, String feature) {
		Refusals collector = CURRENT.get();
		if (collector != null) {
			collector.report(statement, null, feature);
		}
	}

	/** The methods the mapping of a statement produced, so that a printer's refusal of one finds its statement. */
	public static void owns(Method statement, List<Program.Method> methods) {
		Refusals collector = CURRENT.get();
		if (collector != null) {
			Map<String, Method> names = collector.owners.computeIfAbsent(collector.vendor, key -> new HashMap<>());
			methods.forEach(method -> names.put(method.name(), statement));
		}
	}

	/** A method (by its name in the program) that one host's printer cannot write: a refusal in that host. */
	public static void refused(String method, String host, String feature) {
		Refusals collector = CURRENT.get();
		if (collector != null) {
			Method statement = collector.owners.getOrDefault(collector.vendor, Map.of()).get(method);
			if (statement == null) {
				throw new IllegalStateException("refusal of " + collector.vendor + " method " + method
						+ " in " + host + " without an owning statement");
			}
			collector.report(statement, host, feature);
		}
	}

	private void report(Method statement, String host, String feature) {
		if (vendor == null) {
			throw new IllegalStateException("refusal reported outside a vendor's generation");
		}
		reported.add(new Reported(statement, vendor, host, feature, reported.size()));
	}

	/**
	 * The refusal records for the files a generation wrote (path under gen's output folder to text, in write order): one
	 * per reported refusal and host the vendor's code was written for, ordered by file (in write order) and line.
	 *
	 * @throws IllegalStateException when a reported refusal has no call in the files
	 */
	public List<Refusal> records(Map<String, String> files) {
		List<String> paths = new ArrayList<>(files.keySet());
		Map<String, List<Reported>> byFolder = new LinkedHashMap<>();
		for (Reported refusal : reported) {
			for (String host : HOSTS) {
				String folder = refusal.vendor() + "/" + host + "/";
				if ((refusal.host() == null || refusal.host().equals(host))
						&& paths.stream().anyMatch(path -> path.startsWith(folder))) {
					byFolder.computeIfAbsent(folder, key -> new ArrayList<>()).add(refusal);
				}
			}
		}
		List<Refusal> records = new ArrayList<>();
		byFolder.forEach((folder, refusals) -> {
			String host = folder.substring(folder.indexOf('/') + 1, folder.length() - 1);
			Map<String, List<int[]>> calls = new HashMap<>();
			Map<String, Integer> used = new HashMap<>();
			refusals.sort(Comparator.comparingInt((Reported refusal) -> index(refusal.statement()))
					.thenComparingInt(Reported::sequence));
			for (Reported refusal : refusals) {
				String call = call(refusal.vendor(), refusal.feature());
				List<int[]> found = calls.computeIfAbsent(call, key -> occurrences(files, paths, folder, key));
				int n = used.merge(call, 1, Integer::sum) - 1;
				if (n >= found.size()) {
					throw new IllegalStateException("no " + call + " in " + folder + " for statement "
							+ (index(refusal.statement()) + 1));
				}
				int[] at = found.get(n);
				records.add(new Refusal(refusal.statement(), index(refusal.statement()), refusal.vendor(), host,
						refusal.feature(), paths.get(at[0]), at[1] + 1));
			}
		});
		records.sort(Comparator.comparingInt((Refusal record) -> paths.indexOf(record.path()))
				.thenComparingInt(Refusal::line));
		return records;
	}

	/** The text every printer writes for the refusal call's name and arguments. */
	static String call(String vendor, String feature) {
		return "unsupported(" + Syntax.quote(vendor) + ", " + Syntax.quote(feature) + ")";
	}

	/** Where the text occurs in the files of a folder: [index of the path, 0-based line], in write order. */
	private static List<int[]> occurrences(Map<String, String> files, List<String> paths, String folder, String text) {
		List<int[]> result = new ArrayList<>();
		for (int p = 0; p < paths.size(); p++) {
			if (!paths.get(p).startsWith(folder)) {
				continue;
			}
			List<String> lines = files.get(paths.get(p)).lines().toList();
			for (int line = 0; line < lines.size(); line++) {
				for (int at = lines.get(line).indexOf(text); at >= 0; at = lines.get(line).indexOf(text, at + 1)) {
					result.add(new int[] { p, line });
				}
			}
		}
		return result;
	}

	private static int index(Method statement) {
		return statement.eContainer() instanceof Script script ? script.getMethods().indexOf(statement) : -1;
	}
}
