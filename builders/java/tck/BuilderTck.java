package org.ftn.vecdsl.builder.tck;

import java.io.BufferedReader;
import java.io.IOException;
import java.io.InputStreamReader;
import java.io.OutputStream;
import java.lang.reflect.Method;
import java.net.URL;
import java.net.URLClassLoader;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.ArrayList;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Locale;
import java.util.Map;
import java.util.TreeMap;
import java.util.stream.Stream;

import javax.tools.Diagnostic;
import javax.tools.DiagnosticCollector;
import javax.tools.JavaCompiler;
import javax.tools.JavaFileObject;
import javax.tools.StandardJavaFileManager;
import javax.tools.ToolProvider;

import org.ftn.vecdsl.builder.BuilderError;
import org.ftn.vecdsl.builder.Ir2Builder;
import org.ftn.vecdsl.builder.Json;
import org.ftn.vecdsl.builder.nodes.Count;
import org.ftn.vecdsl.builder.nodes.Document;
import org.ftn.vecdsl.builder.nodes.NumberLit;
import org.ftn.vecdsl.builder.nodes.Script;

/**
 * The builder TCK in Java (BUILDERS.md, section 9). No test framework: the build is javac alone, so this class runs
 * the cases and prints one line per case and a summary.
 *
 * <pre>
 * java -cp target/classes:target/tck org.ftn.vecdsl.builder.tck.BuilderTck [--root ../..] [--regen-examples]
 * </pre>
 *
 * The toolchain is `VECDSL_CLI_JAR`, else `vecdsl-cli/target/vecdsl-cli.jar` of the repository, run as `vecdsl serve`
 * with the Java of this process.
 */
public final class BuilderTck {
    private static final String TRICKY = "café 😀 \\ \"q\" 's' \t\n `ticks` ${x} \"\"\" end \u0001";
    private static final String EXAMPLES_PACKAGE = "org.ftn.vecdsl.builder.examples";

    private final Path root;
    private final Path work;
    private int passed;
    private int failed;
    private int skipped;
    private final List<String> failures = new ArrayList<>();

    private BuilderTck(Path root, Path work) {
        this.root = root;
        this.work = work;
    }

    private interface Case {
        void run() throws Exception;
    }

    private void check(String name, Case body) {
        try {
            body.run();
            passed++;
            System.out.println("ok   " + name);
        } catch (Throwable e) {
            failed++;
            String message = name + ": " + e;
            failures.add(message);
            System.out.println("FAIL " + message);
        }
    }

    private void skip(String name, String reason) {
        skipped++;
        System.out.println("skip " + name + ": " + reason);
    }

    private static void require(boolean condition, String message) {
        if (!condition) {
            throw new AssertionError(message);
        }
    }

    // ------------------------------------------------------------------------------------------------ the toolchain

    /** `vecdsl serve` over JSON-RPC on standard streams (vecdsl-cli/PROTOCOL.md), one request at a time. */
    static final class Toolchain implements AutoCloseable {
        private final Process process;
        private final BufferedReader out;
        private final OutputStream in;
        private int ids;

        Toolchain(Path jar) throws IOException {
            String java = Path.of(System.getProperty("java.home"), "bin", "java").toString();
            process = new ProcessBuilder(java, "-jar", jar.toString(), "serve")
                .redirectError(ProcessBuilder.Redirect.DISCARD).start();
            out = new BufferedReader(new InputStreamReader(process.getInputStream(), StandardCharsets.UTF_8));
            in = process.getOutputStream();
            request("initialize", null);
        }

        @SuppressWarnings("unchecked")
        Map<String, Object> request(String method, Map<String, Object> params) throws IOException {
            Map<String, Object> message = new LinkedHashMap<>();
            message.put("jsonrpc", "2.0");
            message.put("id", (long) ++ids);
            message.put("method", method);
            if (params != null) {
                message.put("params", params);
            }
            in.write((Json.write(message) + "\n").getBytes(StandardCharsets.UTF_8));
            in.flush();
            String line = out.readLine();
            if (line == null) {
                throw new IOException("the toolchain closed its output");
            }
            Map<String, Object> answer = Json.parseObject(line);
            if (answer.containsKey("error")) {
                throw new ToolchainError(Json.write(answer.get("error")));
            }
            return (Map<String, Object>) answer.get("result");
        }

        @Override
        public void close() throws IOException {
            in.close();
            try {
                if (!process.waitFor(20, java.util.concurrent.TimeUnit.SECONDS)) {
                    process.destroyForcibly();
                }
            } catch (InterruptedException e) {
                process.destroyForcibly();
                Thread.currentThread().interrupt();
            }
        }
    }

    /** A JSON-RPC error answer of the toolchain. */
    static final class ToolchainError extends IOException {
        private static final long serialVersionUID = 1L;

        ToolchainError(String message) {
            super(message);
        }
    }

    /** What the text gives through `vecdsl serve`: the IR document `vecdsl ir` writes and the IR hash. */
    record Parsed(Map<String, Object> ir, String hash) {}

    private static String targetOf(String sample) {
        return sample.split("_", 2)[0];
    }

    private static Map<String, Object> params(Object... pairs) {
        Map<String, Object> out = new LinkedHashMap<>();
        for (int i = 0; i < pairs.length; i += 2) {
            out.put((String) pairs[i], pairs[i + 1]);
        }
        return out;
    }

    @SuppressWarnings("unchecked")
    private static List<Map<String, Object>> errors(Map<String, Object> answer) {
        List<Map<String, Object>> out = new ArrayList<>();
        for (Object d : (List<Object>) answer.get("diagnostics")) {
            Map<String, Object> diagnostic = (Map<String, Object>) d;
            if ("error".equals(diagnostic.get("severity"))) {
                out.add(diagnostic);
            }
        }
        return out;
    }

    // ------------------------------------------------------------------------------------------------ compiling and loading

    /** javac in process: `--release 21 -Xlint:all -Werror` with the builder on the class path. */
    static List<Diagnostic<? extends JavaFileObject>> compile(List<Path> sources, Path classes, boolean strict)
        throws IOException {
        JavaCompiler compiler = ToolProvider.getSystemJavaCompiler();
        if (compiler == null) {
            throw new IllegalStateException("no system Java compiler: run the TCK with a JDK 21");
        }
        Files.createDirectories(classes);
        DiagnosticCollector<JavaFileObject> diagnostics = new DiagnosticCollector<>();
        try (StandardJavaFileManager files = compiler.getStandardFileManager(diagnostics, Locale.ROOT,
            StandardCharsets.UTF_8)) {
            List<String> options = new ArrayList<>(List.of("--release", "21", "-encoding", "UTF-8", "-implicit:none",
                "-cp", System.getProperty("java.class.path"), "-d", classes.toString()));
            if (strict) {
                options.addAll(List.of("-Xlint:all", "-Werror"));
            }
            compiler.getTask(null, files, diagnostics, options, null,
                files.getJavaFileObjectsFromPaths(sources)).call();
        }
        return diagnostics.getDiagnostics();
    }

    private static void compileClean(List<Path> sources, Path classes) throws IOException {
        List<String> problems = new ArrayList<>();
        for (Diagnostic<? extends JavaFileObject> d : compile(sources, classes, true)) {
            problems.add(d.getKind() + " " + (d.getSource() == null ? "" : d.getSource().getName()) + ":"
                + d.getLineNumber() + ": " + d.getMessage(Locale.ROOT));
        }
        require(problems.isEmpty(), "javac: " + String.join("\n", problems.subList(0, Math.min(5, problems.size()))));
    }

    @SuppressWarnings("unchecked")
    private static Map<String, Object> runProgram(ClassLoader loader, String className) throws Exception {
        Class<?> cls = Class.forName(className, true, loader);
        Method program = cls.getMethod("program");
        Script script = (Script) program.invoke(null);
        return (Map<String, Object>) (Object) script.toIr();
    }

    private static URLClassLoader loader(Path classes) throws IOException {
        return new URLClassLoader(new URL[] {classes.toUri().toURL()}, BuilderTck.class.getClassLoader());
    }

    // ------------------------------------------------------------------------------------------------ cases

    private void run(boolean regen) throws Exception {
        Path samples = root.resolve("org.ftn.vecDSL.tests/samples");
        Path examples = root.resolve("builders/java/examples");
        String jarSetting = System.getenv("VECDSL_CLI_JAR");
        Path jar = jarSetting != null && !jarSetting.isEmpty() ? Path.of(jarSetting)
            : root.resolve("vecdsl-cli/target/vecdsl-cli.jar");
        List<String> names;
        try (Stream<Path> files = Files.list(samples)) {
            names = files.map(p -> p.getFileName().toString()).filter(n -> n.endsWith(".vecDSL"))
                .map(n -> n.substring(0, n.length() - ".vecDSL".length())).sorted().toList();
        }
        System.out.println("builder TCK (java): " + names.size() + " samples, toolchain " + jar);
        require(Files.isRegularFile(jar), "the toolchain is needed: set VECDSL_CLI_JAR to vecdsl-cli.jar");

        try (Toolchain toolchain = new Toolchain(jar)) {
            Map<String, Parsed> parsed = new TreeMap<>();
            for (String name : names) {
                Map<String, Object> answer = toolchain.request("prepare", params("target", targetOf(name), "text",
                    Files.readString(samples.resolve(name + ".vecDSL"), StandardCharsets.UTF_8), "uri",
                    name + ".vecDSL"));
                @SuppressWarnings("unchecked")
                Map<String, Object> ir = (Map<String, Object>) answer.get("ir");
                parsed.put(name, new Parsed(ir, (String) answer.get("irHash")));
            }

            if (regen) {
                Files.createDirectories(examples.resolve("samples"));
                for (String name : names) {
                    Files.writeString(examples.resolve("samples/" + Ir2Builder.className(name) + ".java"),
                        exampleSource(name, parsed.get(name).ir()), StandardCharsets.UTF_8);
                }
                System.out.println("examples written: " + names.size());
                return;
            }

            // 1. Canonical form: the Java canonical JSON gives the toolchain's IR hash of every parsed sample.
            for (String name : names) {
                check("canonical hash equals vecdsl ir --hash: " + name, () -> {
                    Parsed p = parsed.get(name);
                    require(p.ir() != null, "the sample has no IR");
                    require(Json.irHash(p.ir()).equals(p.hash()), Json.irHash(p.ir()) + " != " + p.hash());
                });
            }

            // 2. Round trip: text -> vecdsl serve -> Ir2Builder (both styles) -> javac -> run -> toIr().
            Path roundTrip = work.resolve("roundtrip");
            List<Path> sources = new ArrayList<>();
            for (String style : List.of("short", "nodes")) {
                for (String name : names) {
                    Path file = roundTrip.resolve("src/" + style + "/" + Ir2Builder.className(name) + ".java");
                    Files.createDirectories(file.getParent());
                    Files.writeString(file, Ir2Builder.toSource(parsed.get(name).ir(), style, "tck." + style + "style",
                        Ir2Builder.className(name), name), StandardCharsets.UTF_8);
                    sources.add(file);
                }
            }
            Path roundTripClasses = roundTrip.resolve("classes");
            String compiled;
            try {
                compileClean(sources, roundTripClasses);
                compiled = null;
            } catch (AssertionError e) {
                compiled = e.getMessage();
            }
            String compileError = compiled;
            try (URLClassLoader loader = loader(roundTripClasses)) {
                for (String style : List.of("short", "nodes")) {
                    for (String name : names) {
                        check("round trip (" + style + "): " + name, () -> {
                            require(compileError == null, compileError);
                            Map<String, Object> document = runProgram(loader, "tck." + style + "style."
                                + Ir2Builder.className(name));
                            require("1.1".equals(document.get("vecdsl-ir")), "vecdsl-ir");
                            require(((Map<?, ?>) document.get("spans")).isEmpty(), "spans");
                            require(((Map<?, ?>) document.get("literals")).isEmpty(), "literals");
                            Parsed p = parsed.get(name);
                            require(Json.programIdentity(document).equals(Json.programIdentity(p.ir())),
                                "program identity differs");
                            // The document goes through JSON text, as an application would send it.
                            Map<String, Object> sent = Json.parseObject(Json.write(document));
                            Map<String, Object> answer = toolchain.request("prepare", params("target", targetOf(name),
                                "ir", sent));
                            require(errors(answer).isEmpty(), "errors: " + Json.write(errors(answer)));
                            require(p.hash().equals(answer.get("irHash")), "IR hash " + answer.get("irHash") + " != "
                                + p.hash());
                        });
                    }
                }
            }

            // 3. The committed examples equal Ir2Builder's output and build their samples.
            List<Path> exampleSources = new ArrayList<>();
            for (String name : names) {
                exampleSources.add(examples.resolve("samples/" + Ir2Builder.className(name) + ".java"));
            }
            exampleSources.add(examples.resolve("Quickstart.java"));
            Path exampleClasses = work.resolve("examples");
            String exampleCompile;
            try {
                compileClean(exampleSources, exampleClasses);
                exampleCompile = null;
            } catch (AssertionError | IOException e) {
                exampleCompile = e.getMessage();
            }
            String exampleError = exampleCompile;
            try (URLClassLoader loader = loader(exampleClasses)) {
                for (String name : names) {
                    check("committed example is current and builds the sample: " + name, () -> {
                        Path file = examples.resolve("samples/" + Ir2Builder.className(name) + ".java");
                        require(Files.isRegularFile(file), "missing " + file + "; run: bash builders/java/check.sh"
                            + " --regen-examples");
                        require(Files.readString(file, StandardCharsets.UTF_8).equals(
                            exampleSource(name, parsed.get(name).ir())), "out of date; run: bash builders/java/check.sh"
                                + " --regen-examples");
                        require(exampleError == null, exampleError);
                        Map<String, Object> document = runProgram(loader, EXAMPLES_PACKAGE + "."
                            + Ir2Builder.className(name));
                        require(Json.programIdentity(document).equals(Json.programIdentity(parsed.get(name).ir())),
                            "program identity differs");
                    });
                }
                check("quickstart example builds a program the toolchain accepts", () -> {
                    require(exampleError == null, exampleError);
                    Map<String, Object> document = runProgram(loader, EXAMPLES_PACKAGE + ".Quickstart");
                    Map<String, Object> answer = toolchain.request("prepare", params("target", "duckdb", "ir",
                        Json.parseObject(Json.write(document))));
                    require(errors(answer).isEmpty(), "errors: " + Json.write(errors(answer)));
                });
                // 9. Prepare equality in the Java core, over the committed examples.
                prepareEquality(loader, names, samples, exampleError);
            }

            // 4. The stress program: refused from both entry points.
            check("stress program is refused from both entry points", () -> {
                String text = Files.readString(root.resolve("vecdsl-lint/tests/data/stress.vecDSL"),
                    StandardCharsets.UTF_8);
                Map<String, Object> fromText = toolchain.request("prepare", params("target", "duckdb", "text", text));
                require(fromText.get("ir") == null, "the text has an IR");
                List<Map<String, Object>> errs = errors(fromText);
                require(errs.size() == 1 && "org.eclipse.xtext.diagnostics.Diagnostic.Linking".equals(
                    errs.get(0).get("code")) && "Couldn't resolve reference to VectorCollection 'items'.".equals(
                    errs.get(0).get("message")), "text diagnostics: " + Json.write(errs));
                Script built = Script.builder("stress").description("tab\t and quote")
                    .methods(List.of(Count.builder("items").name("n").build())).build();
                try {
                    toolchain.request("prepare", params("target", "duckdb", "ir", Json.parseObject(Json.write(
                        built.toIr()))));
                    throw new AssertionError("the builder document was accepted");
                } catch (ToolchainError e) {
                    require(e.getMessage().contains("IR reference 'items' does not name exactly one VectorCollection"),
                        e.getMessage());
                }
            });

            // 5. Strings survive Ir2Builder: the stress text's string content and a control character.
            check("strings survive ir2builder", () -> {
                Script program = Script.builder("stress").description(TRICKY)
                    .methods(List.of(Count.builder("items").name("n").build())).build();
                Path file = work.resolve("strings/src/StressStrings.java");
                Files.createDirectories(file.getParent());
                Files.writeString(file, Ir2Builder.toSource(Json.parseObject(Json.write(program.toIr())), "short",
                    "tck.strings", "StressStrings", "strings"), StandardCharsets.UTF_8);
                compileClean(List.of(file), work.resolve("strings/classes"));
                try (URLClassLoader loader = loader(work.resolve("strings/classes"))) {
                    Script again = (Script) Class.forName("tck.strings.StressStrings", true, loader)
                        .getMethod("program").invoke(null);
                    require(again.equals(program), "the record differs");
                    require(TRICKY.equals(again.description()), "the description differs");
                }
            });
        }

        // 6. Typing: the four cases are compile errors with the expected messages on the expected lines.
        Path typing = root.resolve("builders/java/tck/typing");
        List<Path> cases;
        try (Stream<Path> files = Files.list(typing)) {
            cases = files.filter(p -> p.toString().endsWith(".java")).sorted().toList();
        }
        require(cases.size() == 4, "four typing cases expected, found " + cases.size());
        for (Path file : cases) {
            check("typing case rejected by javac: " + file.getFileName(), () -> typingCase(file));
        }

        // 7. Run-time checks for callers that bypass the type checker (reflection, generated code).
        check("run time: a missing required component is a BuilderError", () -> expectBuilderError(
            () -> Count.builder(null).build(), "Count.collection: required"));
        check("run time: a reference that is not a qualified name is a BuilderError", () -> expectBuilderError(
            () -> Count.builder("a..b").build(), "Count.collection: expected a qualified name"));
        check("run time: a null list item is a BuilderError", () -> {
            List<org.ftn.vecdsl.builder.nodes.MethodAny> methods = new ArrayList<>();
            methods.add(null);
            expectBuilderError(() -> Script.builder("p").methods(methods).build(), "Script.methods[0]");
        });
        check("run time: an IR version the schema does not have is a BuilderError", () -> expectBuilderError(
            () -> new Document("2.0", Script.builder("p").build(), null, null), "Document.vecdslIr"));

        // 8. N14: an integral double is written without a fraction.
        check("N14: toJson writes an integral double below 10^15 as a long", () -> {
            require(Long.valueOf(40).equals(NumberLit.builder(40.0).build().toJson().get("value")), "40.0");
            require(Double.valueOf(0.5).equals(NumberLit.builder(0.5).build().toJson().get("value")), "0.5");
            require(Double.valueOf(1e15).equals(NumberLit.builder(1e15).build().toJson().get("value")), "1e15");
            require("{\"$type\":\"NumberLit\",\"value\":40}".equals(Json.write(NumberLit.builder(40.0).build())),
                Json.write(NumberLit.builder(40.0).build()));
        });

        // 9. Prepare equality: run above, with the committed examples (prepareEquality).
    }

    /**
     * 9. Prepare equality (BUILDERS.md, section 9): for each sample on its own target, the Java core's
     * prepare(text) and prepareIr(builder.toIr()) agree (PrepareEquality, compiled only when the core's jar exists).
     */
    private void prepareEquality(ClassLoader loader, List<String> names, Path samples, String exampleError) {
        Method compare;
        try {
            compare = Class.forName("org.ftn.vecdsl.builder.tck.PrepareEquality").getMethod("compare", String.class,
                Map.class, String.class);
        } catch (ClassNotFoundException | NoSuchMethodException | LinkageError e) {
            skip("prepare equality (Java core)", "the Java core is not on the class path: build it with bash "
                + "vdbc-java/core/check.sh --no-tests, then run this check.sh again");
            return;
        }
        for (String name : names) {
            check("prepare equality (Java core): " + name, () -> {
                require(exampleError == null, exampleError);
                Map<String, Object> document = runProgram(loader, EXAMPLES_PACKAGE + "." + Ir2Builder.className(name));
                String text = Files.readString(samples.resolve(name + ".vecDSL"), StandardCharsets.UTF_8);
                Object difference = compare.invoke(null, text, document, targetOf(name));
                require(difference == null, String.valueOf(difference));
            });
        }
    }

    private static String exampleSource(String name, Map<String, Object> ir) {
        return Ir2Builder.toSource(ir, "short", EXAMPLES_PACKAGE, Ir2Builder.className(name),
            name + ": org.ftn.vecDSL.tests/samples/" + name + ".vecDSL as builder code");
    }

    private interface Action {
        void run();
    }

    private static void expectBuilderError(Action action, String needle) {
        try {
            action.run();
        } catch (BuilderError e) {
            require(e.getMessage().contains(needle), e.getMessage());
            return;
        }
        throw new AssertionError("no BuilderError");
    }

    private void typingCase(Path file) throws IOException {
        Map<Long, String> expected = new TreeMap<>();
        List<String> lines = Files.readAllLines(file, StandardCharsets.UTF_8);
        for (int i = 0; i < lines.size(); i++) {
            int at = lines.get(i).indexOf("// E: ");
            if (at >= 0) {
                expected.put((long) i + 1, lines.get(i).substring(at + 6).trim());
            }
        }
        require(!expected.isEmpty(), "no expected error marked");
        Map<Long, List<String>> found = new TreeMap<>();
        for (Diagnostic<? extends JavaFileObject> d : compile(List.of(file), work.resolve("typing"), false)) {
            if (d.getKind() == Diagnostic.Kind.ERROR) {
                // Simple names, as the javac command line prints them.
                String message = d.getMessage(Locale.ROOT).replace("org.ftn.vecdsl.builder.nodes.", "")
                    .replace("java.lang.", "");
                found.computeIfAbsent(d.getLineNumber(), k -> new ArrayList<>()).add(message);
            }
        }
        require(found.keySet().equals(expected.keySet()), "error lines " + found.keySet() + ", expected "
            + expected.keySet() + ": " + found);
        for (Map.Entry<Long, String> entry : expected.entrySet()) {
            require(found.get(entry.getKey()).stream().anyMatch(m -> m.contains(entry.getValue())),
                "line " + entry.getKey() + ": " + found.get(entry.getKey()));
        }
    }

    /** Removes the TCK's temporary folder (outside the repository). */
    private static void deleteTree(Path folder) {
        try (Stream<Path> paths = Files.walk(folder)) {
            for (Path p : paths.sorted(java.util.Comparator.reverseOrder()).toList()) {
                Files.deleteIfExists(p);
            }
        } catch (IOException e) {
            System.out.println("note: the temporary folder " + folder + " was not removed: " + e.getMessage());
        }
    }

    /** Runs the TCK; exit status 1 when a case failed. */
    public static void main(String[] args) throws Exception {
        Path root = Path.of("../..");
        boolean regen = false;
        for (int i = 0; i < args.length; i++) {
            if (args[i].equals("--root")) {
                root = Path.of(args[++i]);
            } else if (args[i].equals("--regen-examples")) {
                regen = true;
            }
        }
        Path work = Files.createTempDirectory("vecdsl-builder-tck-");
        BuilderTck tck = new BuilderTck(root.toAbsolutePath().normalize(), work);
        try {
            tck.run(regen);
        } finally {
            deleteTree(work);
        }
        if (regen) {
            return;
        }
        System.out.println("builder TCK (java): " + tck.passed + " passed, " + tck.failed + " failed, " + tck.skipped
            + " skipped");
        if (tck.failed > 0) {
            System.exit(1);
        }
        System.exit(0);
    }
}
