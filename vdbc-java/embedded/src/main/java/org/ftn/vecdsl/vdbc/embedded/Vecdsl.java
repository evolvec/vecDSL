/*
 * vecdsl-embedded for Java (io.github.evolvec.vecdsl:vecdsl-embedded 0.1.0). Apache-2.0.
 */
package org.ftn.vecdsl.vdbc.embedded;

import java.util.Collections;
import java.util.LinkedHashMap;
import java.util.Map;
import java.util.Objects;
import java.util.regex.Pattern;

import org.ftn.vecdsl.vdbc.Connection;
import org.ftn.vecdsl.vdbc.Connection.PrepareOptions;
import org.ftn.vecdsl.vdbc.ExecutionResult;
import org.ftn.vecdsl.vdbc.PreparedProgram;
import org.ftn.vecdsl.vdbc.PreparedStatement;
import org.ftn.vecdsl.vdbc.Registry;

/**
 * vecDSL programs embedded in Java source (vecdsl-lint/EMBEDDING.md, "The Java helper"). Java has no tagged templates
 * (string templates were a preview in JDK 21 and 22 and were withdrawn), so a program is a text block whose parameters
 * are written {@code $name} and declared with {@code param name : type}, and the values are bound by name:
 *
 * <pre>{@code
 * import org.ftn.vecdsl.vdbc.embedded.Vecdsl;
 *
 * try (PreparedStatement statement = Vecdsl.program("""
 *         script catalog
 *         param q : vector
 *         param maxPrice : float
 *         ...
 *         similar: vector-search in products top 3 query vector $q using embedding
 *             output [title] where price lte $maxPrice
 *         """).bind("q", vector).bind("maxPrice", 60.0).prepare(connection)) {
 *     ExecutionResult result = statement.execute();
 * }
 * }</pre>
 *
 * The text is passed to {@link Connection#prepare(String, PrepareOptions)} unchanged: what the linter and the editor
 * check in the source is, byte for byte, the program the toolchain prepares. Values never enter the text; they are
 * bound on the prepared statement, where the core checks them (VB001 unknown name, VB002 type, VB005 dimension). The
 * linter and the editor find the literal by the call itself: the first argument of {@code Vecdsl.program(} or
 * {@code Vecdsl.of(} (or of a statically imported {@code program(} or {@code of(}) in a file importing this package,
 * whose text begins with {@code script}.
 *
 * <p>A {@link Program} is immutable: {@code bind} returns a new program, so one constant program can be shared by
 * threads and bound per call.
 */
public final class Vecdsl {

	/** The version of this helper. */
	public static final String VERSION = "0.1.0";

	private static final Pattern NAME = Pattern.compile("[A-Za-z_][A-Za-z0-9_]*");

	private Vecdsl() {
	}

	/** A program with no bindings yet. */
	public static Program program(String text) {
		return new Program(Objects.requireNonNull(text, "text"), Map.of());
	}

	/** A program and the values of its {@code $name} parameters. */
	public static Program of(String text, Map<String, ?> parameters) {
		return program(text).bindAll(parameters);
	}

	/** A vecDSL program text and the values bound to its parameters, by name. */
	public static final class Program {

		private final String text;
		private final Map<String, Object> bindings;

		Program(String text, Map<String, Object> bindings) {
			this.text = text;
			this.bindings = bindings;
		}

		/** The program text, as written. */
		public String text() {
			return text;
		}

		/** The bound values in binding order (unmodifiable; a value may be null, a JSON null). */
		public Map<String, Object> bindings() {
			return bindings;
		}

		/**
		 * A new program with {@code value} bound to {@code $name}. The name is written without {@code $}. Values as
		 * {@link PreparedStatement#bind(String, Object)} takes them: float[] (vector), SparseVector, float[][]
		 * (multi_vector), String, long, double, boolean, a List of String, a List of Map (records), a JSON tree.
		 *
		 * @throws IllegalArgumentException when the name is not a vecDSL identifier
		 */
		public Program bind(String name, Object value) {
			Objects.requireNonNull(name, "name");
			if (!NAME.matcher(name).matches()) {
				throw new IllegalArgumentException(name.startsWith("$")
					? "bind \"" + name.substring(1) + "\", without the $ (the program writes $" + name.substring(1) + ")"
					: "\"" + name + "\" is not a vecDSL parameter name");
			}
			Map<String, Object> next = new LinkedHashMap<>(bindings);
			next.put(name, value);
			return new Program(text, Collections.unmodifiableMap(next));
		}

		/** A new program with every entry of {@code parameters} bound. */
		public Program bindAll(Map<String, ?> parameters) {
			Program program = this;
			for (Map.Entry<String, ?> entry : Objects.requireNonNull(parameters, "parameters").entrySet()) {
				program = program.bind(entry.getKey(), entry.getValue());
			}
			return program;
		}

		/** Prepares the text on the connection (its target) and binds the values; the statement is closed again when a
		 * value is refused. */
		public PreparedStatement prepare(Connection connection, PrepareOptions options) {
			PreparedStatement statement = Objects.requireNonNull(connection, "connection").prepare(text, options);
			try {
				if (!bindings.isEmpty()) {
					statement.bindAll(bindings);
				}
			} catch (RuntimeException e) {
				close(statement, e);
				throw e;
			}
			return statement;
		}

		/** {@link #prepare(Connection, PrepareOptions)} with the default options. */
		public PreparedStatement prepare(Connection connection) {
			return prepare(connection, PrepareOptions.DEFAULT);
		}

		/** Detached preparation for a target (SPEC 6.1, item 5): diagnostics, IR, statements, nothing executed and
		 * nothing bound. */
		public PreparedProgram check(String target) {
			return Registry.get().prepare(text, Objects.requireNonNull(target, "target"));
		}

		/** Prepares, binds, executes every statement and closes the statement. */
		public ExecutionResult execute(Connection connection) {
			try (PreparedStatement statement = prepare(connection)) {
				return statement.execute();
			}
		}

		private static void close(PreparedStatement statement, RuntimeException cause) {
			try {
				statement.close();
			} catch (RuntimeException suppressed) {
				cause.addSuppressed(suppressed);
			}
		}

		/** Equal text and equal bindings. Array values are compared by identity, as {@link Map#equals} does. */
		@Override
		public boolean equals(Object other) {
			return other instanceof Program p && p.text.equals(text) && p.bindings.equals(bindings);
		}

		@Override
		public int hashCode() {
			return Objects.hash(text, bindings);
		}

		/** The first line of the text and the bound names; never the values (SPEC 13, item 3: no bound values in logs). */
		@Override
		public String toString() {
			int end = text.indexOf('\n');
			String first = (end < 0 ? text : text.substring(0, end)).strip();
			return "Vecdsl.Program[" + first + ", bound " + bindings.keySet() + "]";
		}
	}
}
