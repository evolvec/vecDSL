/*
 * VDBC 0.1 core for Java (io.github.evolvec.vecdsl:vecdsl-driver). Apache-2.0.
 */
package org.ftn.vecdsl.vdbc.core;

import java.io.ByteArrayOutputStream;
import java.io.File;
import java.io.IOException;
import java.io.OutputStream;
import java.lang.invoke.MethodHandle;
import java.lang.invoke.MethodHandles;
import java.lang.invoke.MethodType;
import java.lang.reflect.Constructor;
import java.lang.reflect.InvocationTargetException;
import java.lang.reflect.Method;
import java.lang.reflect.Modifier;
import java.net.URI;
import java.net.URISyntaxException;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.security.CodeSource;
import java.util.ArrayList;
import java.util.LinkedHashMap;
import java.util.LinkedHashSet;
import java.util.List;
import java.util.Locale;
import java.util.Map;
import java.util.Set;
import java.util.concurrent.ConcurrentHashMap;
import java.util.regex.Matcher;
import java.util.regex.Pattern;

import javax.tools.Diagnostic;
import javax.tools.DiagnosticCollector;
import javax.tools.FileObject;
import javax.tools.ForwardingJavaFileManager;
import javax.tools.JavaCompiler;
import javax.tools.JavaFileManager;
import javax.tools.JavaFileObject;
import javax.tools.SimpleJavaFileObject;
import javax.tools.StandardJavaFileManager;
import javax.tools.ToolProvider;

import org.ftn.vecdsl.vdbc.SparseVector;

/**
 * Loading a generated Java module (SPEC 3.1, items 1 and 2; D1): the core compiles the .java files the toolchain
 * generated for the program (the program class and the runtime library next to it) in memory with javax.tools, loads
 * them in a class loader of their own (one per prepared program module, its parent the driver's class loader, so the
 * vendor SDK the driver depends on is visible), and binds each statement to its generated method.
 *
 * <p>
 * What the core reads from the generated module, and nothing else: the manifest (the files are verified against it
 * again just before the compile), and the program's {@code run} method, read as text and never executed: one call per
 * top-level statement in document order, {@code program.<method>(<conv>(values.get("<name>")), ...)}, which gives
 * the method and, per argument, the vecDSL parameter and the runtime's converter. The statement's plan is a
 * {@link MethodHandle} of type (Object runtimeClient, Map bindings) to Object that builds the program class over the
 * runtime client and calls the method with the converted bound values.
 *
 * <p>
 * Compiled modules are kept in memory for the life of the JVM, keyed by the five cache key parts; they are not cached
 * on disk: the sources are, in the module cache, and a compile of one program takes well under a
 * second.
 */
final class JavaModule {

	private JavaModule() {
	}

	/** The module cannot be loaded; detail is the diagnostic's detail code. */
	static final class LoadFailure extends Exception {
		private static final long serialVersionUID = 1L;
		final String detail;

		LoadFailure(String message, String detail) {
			super(message);
			this.detail = detail;
		}
	}

	/** One statement's call in the generated run: the method name and its arguments (converter, vecDSL name). */
	record Call(String key, String method, List<String[]> arguments) {
	}

	/** A loaded module: its loader, the program class and the calls in document order. */
	record Loaded(ClassLoader loader, Class<?> program, List<Call> calls, List<Class<?>> runtimes) {
	}

	private static final Map<ModuleCache.Key, Loaded> LOADED = new ConcurrentHashMap<>();

	private static final Pattern PACKAGE = Pattern.compile("^package\\s+([\\w.]+)\\s*;", Pattern.MULTILINE);
	private static final Pattern RUN = Pattern.compile("public\\s+static\\s+Map<String,\\s*Object>\\s+run\\(");
	private static final Pattern CALL = Pattern.compile("program\\.(\\w+)\\((.*)\\);\\s*$");
	private static final Pattern PUT = Pattern.compile("^\\s*results\\.put\\(\"((?:[^\"\\\\]|\\\\.)*)\",\\s*(.*)$");
	/** An argument of a call: a value read by a function of the runtime, or a `json` value as it is bound. */
	private static final Pattern ARGUMENT = Pattern
			.compile("(?:(\\w+)\\()?values\\.get\\(\"((?:[^\"\\\\]|\\\\.)*)\"\\)");

	/** Compiles and loads a module, or returns the one already loaded for the key. */
	static Loaded load(ModuleCache.Module module, ModuleCache.Key key, ClassLoader parent) throws LoadFailure {
		Loaded known = LOADED.get(key);
		if (known != null) {
			return known;
		}
		Loaded loaded = compile(module, parent);
		Loaded raced = LOADED.putIfAbsent(key, loaded);
		return raced != null ? raced : loaded;
	}

	@SuppressWarnings("unchecked")
	private static Loaded compile(ModuleCache.Module module, ClassLoader parent) throws LoadFailure {
		Map<String, String> sources = new LinkedHashMap<>();
		for (Object item : Ir.list(module.manifest().get("files"))) {
			Map<String, Object> entry = (Map<String, Object>) item;
			String path = String.valueOf(entry.get("path"));
			if (!path.endsWith(".java")) {
				continue;
			}
			byte[] bytes;
			try {
				bytes = Files.readAllBytes(module.folder().resolve(path));
			} catch (IOException e) {
				throw new LoadFailure("the generated file " + path + " cannot be read: " + e.getMessage(),
						"vecdsl.core.load");
			}
			if (!CoverageIndex.sha256(bytes).equals(entry.get("sha256"))) {
				throw new LoadFailure("the generated file " + path + " changed after prepare (SHA-256)",
						"vecdsl.core.load");
			}
			sources.put(path, new String(bytes, StandardCharsets.UTF_8));
		}
		String programPath = null;
		for (Map.Entry<String, String> source : sources.entrySet()) {
			if (RUN.matcher(source.getValue()).find() && !source.getKey().endsWith("Runtime.java")) {
				programPath = source.getKey();
				break;
			}
		}
		if (programPath == null) {
			throw new LoadFailure("the generated module has no program class with a run method", "vecdsl.core.load");
		}
		String programSource = sources.get(programPath);
		Matcher pkg = PACKAGE.matcher(programSource);
		String packageName = pkg.find() ? pkg.group(1) : "";
		String simple = programPath.substring(programPath.lastIndexOf('/') + 1, programPath.length() - 5);
		String programClass = packageName.isEmpty() ? simple : packageName + "." + simple;
		List<Call> calls = calls(programSource);

		JavaCompiler compiler = ToolProvider.getSystemJavaCompiler();
		if (compiler == null) {
			throw new LoadFailure("no Java compiler in this runtime (javax.tools): the core needs a JDK, not a JRE, "
					+ "to load generated modules", "vecdsl.core.compile");
		}
		DiagnosticCollector<JavaFileObject> diagnostics = new DiagnosticCollector<>();
		Map<String, ByteArrayOutputStream> classes = new ConcurrentHashMap<>();
		List<JavaFileObject> units = new ArrayList<>();
		for (Map.Entry<String, String> source : sources.entrySet()) {
			units.add(new Source(source.getKey(), source.getValue()));
		}
		List<String> options = List.of("-proc:none", "-nowarn", "-encoding", "UTF-8", "-g", "-classpath",
				classPath(parent));
		try (StandardJavaFileManager standard = compiler.getStandardFileManager(diagnostics, Locale.ROOT,
				StandardCharsets.UTF_8); JavaFileManager files = new Memory(standard, classes)) {
			Boolean ok = compiler.getTask(null, files, diagnostics, options, null, units).call();
			if (!Boolean.TRUE.equals(ok)) {
				StringBuilder errors = new StringBuilder();
				for (Diagnostic<? extends JavaFileObject> d : diagnostics.getDiagnostics()) {
					if (d.getKind() == Diagnostic.Kind.ERROR && errors.length() < 600) {
						errors.append(d.getSource() == null ? "" : d.getSource().getName()).append(':')
								.append(d.getLineNumber()).append(": ").append(d.getMessage(Locale.ROOT)).append("; ");
					}
				}
				throw new LoadFailure("the generated Java module does not compile: " + errors,
						"vecdsl.core.compile");
			}
		} catch (IOException e) {
			throw new LoadFailure("the generated Java module cannot be compiled: " + e.getMessage(),
					"vecdsl.core.compile");
		}
		Map<String, byte[]> bytes = new LinkedHashMap<>();
		classes.forEach((name, out) -> bytes.put(name, out.toByteArray()));
		ClassLoader loader = new ModuleLoader(bytes, parent);
		try {
			Class<?> program = Class.forName(programClass, true, loader);
			List<Class<?>> runtimes = new ArrayList<>();
			for (String name : bytes.keySet()) {
				if (name.endsWith("Runtime") && !name.contains("$")) {
					runtimes.add(Class.forName(name, false, loader));
				}
			}
			return new Loaded(loader, program, calls, runtimes);
		} catch (ClassNotFoundException | LinkageError e) {
			throw new LoadFailure("the generated program class " + programClass + " cannot be loaded: " + e,
					"vecdsl.core.load");
		}
	}

	/** The calls of the generated run method, one per top-level statement, in document order. */
	static List<Call> calls(String source) throws LoadFailure {
		Matcher run = RUN.matcher(source);
		if (!run.find()) {
			throw new LoadFailure("the generated program has no run method", "vecdsl.core.load");
		}
		List<Call> calls = new ArrayList<>();
		String body = source.substring(run.end());
		int end = body.indexOf("\n    }");
		if (end >= 0) {
			body = body.substring(0, end);
		}
		for (String line : body.split("\n")) {
			String text = line.strip();
			String key = null;
			Matcher put = PUT.matcher(text);
			String rest = text;
			if (put.find()) {
				key = put.group(1);
				rest = put.group(2);
				if (rest.equals("null);")) {
					continue;
				}
				// results.put("k", program.m(...)); : drop the closing parenthesis of put
				if (rest.endsWith("));")) {
					rest = rest.substring(0, rest.length() - 2) + ";";
				}
			}
			Matcher call = CALL.matcher(rest);
			if (!call.find() || !rest.startsWith("program.")) {
				continue;
			}
			List<String[]> arguments = new ArrayList<>();
			Matcher argument = ARGUMENT.matcher(call.group(2));
			while (argument.find()) {
				arguments.add(new String[] {argument.group(1), ModuleCache.unquote("\"" + argument.group(2) + "\"")});
			}
			calls.add(new Call(key == null ? call.group(1) : key, call.group(1), arguments));
		}
		return calls;
	}

	private static String classPath(ClassLoader parent) {
		Set<String> entries = new LinkedHashSet<>();
		String own = System.getProperty("java.class.path");
		if (own != null && !own.isEmpty()) {
			for (String entry : own.split(File.pathSeparator)) {
				entries.add(entry);
			}
		}
		// the driver's jar and its class loader's jars (a driver loaded by a class loader of its own)
		for (ClassLoader loader = parent; loader != null; loader = loader.getParent()) {
			if (loader instanceof java.net.URLClassLoader urls) {
				for (java.net.URL url : urls.getURLs()) {
					try {
						entries.add(Path.of(url.toURI()).toString());
					} catch (URISyntaxException | IllegalArgumentException e) {
						// not a file location
					}
				}
			}
		}
		return String.join(File.pathSeparator, entries);
	}

	/** The location of a class, for the compile class path of a driver class loaded from a jar of its own. */
	static String location(Class<?> type) {
		CodeSource source = type.getProtectionDomain().getCodeSource();
		if (source == null || source.getLocation() == null) {
			return null;
		}
		try {
			return Path.of(source.getLocation().toURI()).toString();
		} catch (URISyntaxException e) {
			return null;
		}
	}

	private static final class Source extends SimpleJavaFileObject {
		private final String content;

		Source(String path, String content) {
			super(URI.create("string:///" + path), Kind.SOURCE);
			this.content = content;
		}

		@Override
		public CharSequence getCharContent(boolean ignoreEncodingErrors) {
			return content;
		}
	}

	private static final class Memory extends ForwardingJavaFileManager<StandardJavaFileManager> {
		private final Map<String, ByteArrayOutputStream> classes;

		Memory(StandardJavaFileManager standard, Map<String, ByteArrayOutputStream> classes) {
			super(standard);
			this.classes = classes;
		}

		@Override
		public JavaFileObject getJavaFileForOutput(Location location, String className, JavaFileObject.Kind kind,
				FileObject sibling) {
			return new SimpleJavaFileObject(URI.create("mem:///" + className.replace('.', '/') + kind.extension),
					kind) {
				@Override
				public OutputStream openOutputStream() {
					ByteArrayOutputStream out = new ByteArrayOutputStream();
					classes.put(className, out);
					return out;
				}
			};
		}
	}

	private static final class ModuleLoader extends ClassLoader {
		private final Map<String, byte[]> classes;

		ModuleLoader(Map<String, byte[]> classes, ClassLoader parent) {
			super("vecdsl-module", parent);
			this.classes = classes;
		}

		@Override
		protected Class<?> findClass(String name) throws ClassNotFoundException {
			byte[] bytes = classes.get(name);
			if (bytes == null) {
				throw new ClassNotFoundException(name);
			}
			return defineClass(name, bytes, 0, bytes.length);
		}
	}

	// ------------------------------------------------------------------------------------------------ the handles

	/** What the handle of one statement holds. */
	private record Bound(Constructor<?> constructor, Method method, Method[] converters, String[] names) {
	}

	private static final MethodHandle INVOKE;

	static {
		try {
			INVOKE = MethodHandles.lookup().findStatic(JavaModule.class, "invoke",
					MethodType.methodType(Object.class, Bound.class, Object.class, Map.class));
		} catch (NoSuchMethodException | IllegalAccessException e) {
			throw new ExceptionInInitializerError(e);
		}
	}

	/**
	 * The handle of one call: (Object runtimeClient, Map bindings) to Object. The program class is built over the
	 * runtime client, each bound value converted to the form the generated code reads (float[] to a List of Float,
	 * SparseVector to {indices, values}, float[][] to a List of Lists) and passed through the runtime's converter.
	 */
	static MethodHandle handle(Loaded loaded, Call call) throws LoadFailure {
		Constructor<?> constructor = null;
		for (Constructor<?> c : loaded.program().getConstructors()) {
			if (c.getParameterCount() == 1) {
				constructor = c;
			}
		}
		if (constructor == null) {
			throw new LoadFailure("the generated program class has no constructor over a client", "vecdsl.core.load");
		}
		Method method = null;
		for (Method m : loaded.program().getMethods()) {
			if (m.getName().equals(call.method()) && !Modifier.isStatic(m.getModifiers())
					&& m.getParameterCount() == call.arguments().size()) {
				method = m;
			}
		}
		if (method == null) {
			throw new LoadFailure("the generated program class has no method " + call.method(), "vecdsl.core.load");
		}
		Method[] converters = new Method[call.arguments().size()];
		String[] names = new String[call.arguments().size()];
		for (int i = 0; i < converters.length; i++) {
			String converter = call.arguments().get(i)[0];
			names[i] = call.arguments().get(i)[1];
			if (converter == null) {
				continue;
			}
			converters[i] = converter(loaded, converter);
			if (converters[i] == null) {
				throw new LoadFailure("the generated runtime has no converter " + converter, "vecdsl.core.load");
			}
		}
		return MethodHandles.insertArguments(INVOKE, 0, new Bound(constructor, method, converters, names));
	}

	private static Method converter(Loaded loaded, String name) {
		List<Class<?>> owners = new ArrayList<>();
		owners.add(loaded.program());
		owners.addAll(loaded.runtimes());
		for (Class<?> owner : owners) {
			for (Method m : owner.getMethods()) {
				if (m.getName().equals(name) && Modifier.isStatic(m.getModifiers()) && m.getParameterCount() == 1) {
					return m;
				}
			}
		}
		return null;
	}

	/**
	 * The handle's body. The runtime client is the session's runtimeClient(): the generated runtime's client object
	 * itself, or a {@code java.util.function.Function} from the generated runtime class (for example
	 * {@code vecdsl.productcatalog.DuckdbRuntime}) to its client. The Java generators copy the runtime library into the
	 * program's own package, so one runtime class exists per generated module; a driver gives the function, which
	 * builds (and keeps) the client of each module it is asked for, over the connection's vendor client or URL.
	 */
	@SuppressWarnings({"unused", "unchecked"})
	private static Object invoke(Bound bound, Object client, Map<?, ?> bindings) throws Throwable {
		Class<?> clientType = bound.constructor().getParameterTypes()[0];
		if (client instanceof java.util.function.Function<?, ?> factory && !clientType.isInstance(client)) {
			Class<?> runtime = clientType.getDeclaringClass() != null ? clientType.getDeclaringClass() : clientType;
			client = ((java.util.function.Function<Class<?>, Object>) factory).apply(runtime);
		}
		try {
			Object program = bound.constructor().newInstance(client);
			Object[] arguments = new Object[bound.converters().length];
			for (int i = 0; i < arguments.length; i++) {
				Object value = generatedForm(bindings.get(bound.names()[i]));
				arguments[i] = bound.converters()[i] == null ? value : bound.converters()[i].invoke(null, value);
			}
			return bound.method().invoke(program, arguments);
		} catch (InvocationTargetException e) {
			throw e.getCause();
		}
	}

	/** A bound host value in the form the generated code reads (the values of its own run method). */
	static Object generatedForm(Object value) {
		if (value instanceof float[] floats) {
			List<Object> out = new ArrayList<>(floats.length);
			for (float f : floats) {
				out.add(f);
			}
			return out;
		}
		if (value instanceof double[] doubles) {
			List<Object> out = new ArrayList<>(doubles.length);
			for (double d : doubles) {
				out.add(d);
			}
			return out;
		}
		if (value instanceof float[][] rows) {
			List<Object> out = new ArrayList<>(rows.length);
			for (float[] row : rows) {
				out.add(generatedForm(row));
			}
			return out;
		}
		if (value instanceof SparseVector sparse) {
			Map<String, Object> out = new LinkedHashMap<>();
			List<Object> indices = new ArrayList<>();
			for (int i : sparse.indices()) {
				indices.add((long) i);
			}
			out.put("indices", indices);
			out.put("values", generatedForm(sparse.values()));
			return out;
		}
		return value;
	}
}
