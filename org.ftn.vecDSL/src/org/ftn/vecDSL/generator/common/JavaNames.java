package org.ftn.vecDSL.generator.common;

import java.util.Set;
import java.util.function.Function;
import java.util.regex.Matcher;
import java.util.regex.Pattern;
import java.util.stream.Collectors;

/**
 * Keeps the statements of a program apart from the methods a generated Java class already has. The class imports the functions of its runtime
 * library statically, and a method of the class hides every imported function of the same name, whatever its parameters. A call of
 * such a function is qualified with the runtime class, so the statement keeps its name; a statement named like a method of
 * java.lang.Object, which a class cannot declare again with another result, gets an underscore. A program without such a name is
 * returned unchanged.
 */
public final class JavaNames {

	private static final Pattern DECLARED = Pattern.compile("^    public \\S.*? (\\w+)\\(", Pattern.MULTILINE);
	private static final Pattern FUNCTION = Pattern.compile("^\\t(?:public |private )?static [^=;(]*?(\\w+)\\(", Pattern.MULTILINE);
	/** A string literal, a comment line, or a name before a parenthesis. */
	private static final Pattern CALL = Pattern.compile("\"(?:[^\"\\\\\\n]|\\\\.)*+\"|//[^\\n]*|\\b(?<name>[a-zA-Z_]\\w*)\\(");
	/** Methods every program class has; its runtime's connect is called by its qualified name. */
	private static final Set<String> OWN = Set.of("connect", "close", "run", "main");
	private static final Set<String> OBJECT = Set.of("clone", "finalize", "getClass", "hashCode", "notify", "notifyAll", "toString", "wait");

	private JavaNames() {
	}

	/** The source of the program class with every call of a function that a method of the class hides qualified. */
	public static String resolve(String module, String runtime, String runtimeClass) {
		Set<String> declared = names(DECLARED, module);
		Set<String> hidden = names(FUNCTION, runtime);
		hidden.retainAll(declared);
		hidden.removeAll(OWN);
		Set<String> inherited = declared.stream().filter(OBJECT::contains).collect(Collectors.toSet());
		if (hidden.isEmpty() && inherited.isEmpty()) return module;
		return replace(module, call -> {
			String name = call.group("name");
			int start = call.start("name");
			boolean qualified = module.charAt(start - 1) == '.' || module.charAt(start - 1) == ':' || follows(module, start, "new ");
			boolean declaration = !qualified && module.charAt(start - 1) == ' ' && !follows(module, start, "return ")
					&& module.startsWith("    public ", module.lastIndexOf('\n', start) + 1);
			if (declaration || follows(module, start, "program.")) return inherited.contains(name) ? name + "_" : name;
			return !qualified && hidden.contains(name) ? runtimeClass + "." + name : name;
		});
	}

	private static boolean follows(String module, int start, String text) {
		return module.startsWith(text, start - text.length());
	}

	private static Set<String> names(Pattern pattern, String text) {
		return pattern.matcher(text).results().map(match -> match.group(1)).collect(Collectors.toSet());
	}

	private static String replace(String module, Function<Matcher, String> change) {
		Matcher call = CALL.matcher(module);
		StringBuilder out = new StringBuilder();
		int end = 0;
		while (call.find()) {
			if (call.group("name") == null) continue;
			out.append(module, end, call.start("name")).append(change.apply(call));
			end = call.end("name");
		}
		return out.append(module, end, module.length()).toString();
	}
}
