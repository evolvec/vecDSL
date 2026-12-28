package org.ftn.vecDSL.tests;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertTrue;

import java.io.IOException;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.ArrayList;
import java.util.Comparator;
import java.util.HashMap;
import java.util.List;
import java.util.Map;
import java.util.regex.Matcher;
import java.util.regex.Pattern;
import java.util.stream.Collectors;
import java.util.stream.Stream;

import org.eclipse.emf.common.util.URI;
import org.eclipse.xtext.resource.XtextResource;
import org.eclipse.xtext.resource.XtextResourceSet;
import org.eclipse.xtext.testing.InjectWith;
import org.eclipse.xtext.testing.extensions.InjectionExtension;
import org.eclipse.xtext.util.CancelIndicator;
import org.ftn.vecDSL.editor.StatementCode;
import org.ftn.vecDSL.generator.Refusals;
import org.ftn.vecDSL.generator.VecDSLOutputConfigurationProvider;
import org.ftn.vecDSL.vecDSL.Method;
import org.ftn.vecDSL.vecDSL.Script;
import org.junit.jupiter.api.DynamicTest;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.TestFactory;
import org.junit.jupiter.api.extension.ExtendWith;

import com.google.inject.Inject;
import com.google.inject.Provider;

/**
 * The refusal records the generators report ({@link Refusals}, through {@link StatementCode#generate}) against the
 * generated code: every sample of spec/conformance, as written and without its targets line, for every target in the
 * three host languages. The oracle is a scan of the generated files for the refusal call of each host, written with
 * regular expressions independently of the generators: the records and the calls in the program files must be the same
 * (file, line, vendor, feature) lists, and no record may point into the runtime library a generator copies next to the
 * program, whose own checks are not refusals of the generator. Each record's statement is checked too: its generated
 * lines, found by generating the program again with only that statement's label changed, contain the call.
 */
@ExtendWith(InjectionExtension.class)
@InjectWith(VecDSLInjectorProvider.class)
public class RefusalRecordsTest {

	private static final Path CONFORMANCE = Path.of("..", "spec", "conformance");
	private static final Pattern TARGETS_LINE = Pattern.compile("(?m)^targets \\[[^\\]]*\\]\\r?\\n");
	private static final String HOSTS = String.join(",", Refusals.HOSTS);
	private static final String WITHOUT_TARGETS = " without targets";

	private static final String LITERAL = "(\"(?:[^\"\\\\]|\\\\.)*\"|'(?:[^'\\\\]|\\\\.)*')";
	private static final String ARGUMENTS = "\\(\\s*" + LITERAL + "\\s*,\\s*" + LITERAL + "\\s*\\)";

	/** The refusal call of each host, with the vendor and feature literals as groups 1 and 2. */
	private static final Map<String, Pattern> CALLS = Map.of(
			"python", Pattern.compile("\\brt\\.unsupported" + ARGUMENTS),
			"typescript", Pattern.compile("\\brt\\.unsupported" + ARGUMENTS),
			"java", Pattern.compile("\\bthrow\\s+(?:[A-Za-z_$][\\w$]*\\.)*unsupported" + ARGUMENTS));

	/** A refusal call as the oracle sees it, or a record reduced to the same fields. */
	private record Call(String path, int line, String vendor, String feature) {
	}

	@Inject
	private Provider<XtextResourceSet> resourceSets;

	private XtextResource load(String name, String text) throws IOException {
		XtextResourceSet set = resourceSets.get();
		XtextResource resource = (XtextResource) set.createResource(URI.createURI("synthetic:/" + name + ".vecDSL"));
		resource.load(new java.io.ByteArrayInputStream(text.getBytes(StandardCharsets.UTF_8)),
				Map.of(XtextResource.OPTION_ENCODING, StandardCharsets.UTF_8.name()));
		return resource;
	}

	private static List<Path> samples() throws IOException {
		try (Stream<Path> folders = Files.list(CONFORMANCE)) {
			return folders.filter(folder -> Files.isRegularFile(folder.resolve("ir.json"))).sorted().toList();
		}
	}

	/** Every sample as written and, when it has a targets line, without it: the programs of serve_client --sweep. */
	private static List<String[]> programs() throws IOException {
		List<String[]> programs = new ArrayList<>();
		for (Path sample : samples()) {
			String name = sample.getFileName().toString();
			String text = Files.readString(sample.resolve("program.vecDSL"), StandardCharsets.UTF_8);
			programs.add(new String[] { name, text });
			Matcher line = TARGETS_LINE.matcher(text);
			if (line.find()) {
				programs.add(new String[] { name + WITHOUT_TARGETS, line.replaceFirst("") });
			}
		}
		return programs;
	}

	@TestFactory
	public List<DynamicTest> recordsAreTheRefusalCallsOfEverySampleForEveryTargetAndHost() throws IOException {
		List<DynamicTest> tests = new ArrayList<>();
		for (String[] program : programs()) {
			tests.add(DynamicTest.dynamicTest(program[0], () -> check(program[0], program[1])));
		}
		return tests;
	}

	private void check(String name, String text) throws IOException {
		XtextResource resource = load(name.replace(' ', '_'), text);
		assertTrue(resource.getErrors().isEmpty(), name + ": " + resource.getErrors());
		Script script = (Script) resource.getContents().get(0);
		for (String vendor : VecDSLOutputConfigurationProvider.VENDORS) {
			StatementCode.Code code;
			try {
				code = StatementCode.generate(resource, null, vendor, HOSTS, CancelIndicator.NullImpl);
			} catch (RuntimeException e) {
				// The Weaviate generator fails on five full samples without targets line (the known failures that
				// vecdsl gen reports with exit status 3); no other generator may fail.
				assertEquals("weaviate", vendor, name + ": " + e);
				continue;
			}
			List<Call> records = code.refusals().stream()
					.map(record -> new Call(record.path(), record.line(), record.vendor(), record.feature())).toList();
			List<Call> calls = new ArrayList<>();
			for (String host : Refusals.HOSTS) {
				calls.addAll(scan(host, code.files(), vendor + "/" + host + "/", false));
				for (Call call : scan(host, code.files(), vendor + "/" + host + "/", true)) {
					assertFalse(records.contains(call), name + ", " + vendor + ": a runtime library check " + call);
				}
			}
			assertEquals(sorted(calls), sorted(records), name + ", " + vendor);
			for (Refusals.Refusal record : code.refusals()) {
				assertEquals(record.vendor(), vendor);
				assertEquals(script.getMethods().indexOf(record.statement()), record.index());
				assertEquals(record.feature() + " is not supported for target " + vendor, record.message());
				assertTrue(record.path().startsWith(vendor + "/" + record.host() + "/"), record.toString());
			}
			checkStatements(name, resource, vendor, code, !name.endsWith(WITHOUT_TARGETS));
		}
	}

	/**
	 * Each record's statement owns its call: the call lies within the statement's generated lines (the lines that
	 * change when only the statement's label changes, widened to their members), as the earlier scan attributed it.
	 * Checked for every record of a program as written and, for a program without its targets line, for the refusals
	 * in some hosts only (a printer's refusals, attributed through the method's owner): finding a statement's lines
	 * generates the program once more per statement, which for every record of those programs takes minutes.
	 */
	private static void checkStatements(String name, XtextResource resource, String vendor, StatementCode.Code code,
			boolean every) {
		Map<String, Long> hosts = code.refusals().stream().collect(Collectors.groupingBy(
				record -> record.index() + " " + record.feature(), Collectors.counting()));
		long hostCount = code.files().keySet().stream().filter(path -> path.startsWith(vendor + "/"))
				.map(path -> path.split("/")[1]).filter(Refusals.HOSTS::contains).distinct().count();
		Map<Method, List<StatementCode.Section>> sections = new HashMap<>();
		for (Refusals.Refusal record : code.refusals()) {
			if (!every && hosts.get(record.index() + " " + record.feature()) == hostCount) {
				continue;
			}
			List<StatementCode.Section> lines = sections.computeIfAbsent(record.statement(), statement -> StatementCode
					.generate(resource, statement, vendor, HOSTS, CancelIndicator.NullImpl).sections());
			int line = record.line() - 1;
			assertTrue(lines.stream().anyMatch(section -> section.path().equals(record.path())
					&& section.start() <= line && line < section.end()),
					name + ", " + vendor + ": " + record.path() + ":" + record.line() + " is not in the lines of "
							+ (record.index() + 1) + " " + record.statement().getName());
		}
	}

	@Test
	public void milvusRefusesSomeConstructsInJavaOnly() throws IOException {
		String text = Files.readString(CONFORMANCE.resolve("elasticsearch_full").resolve("program.vecDSL"),
				StandardCharsets.UTF_8);
		XtextResource resource = load("elasticsearch_full", TARGETS_LINE.matcher(text).replaceFirst(""));
		StatementCode.Code code = StatementCode.generate(resource, null, "milvus", HOSTS, CancelIndicator.NullImpl);
		List<String> python = features(code, "python");
		assertEquals(python, features(code, "typescript"));
		List<String> javaOnly = new ArrayList<>(features(code, "java"));
		python.forEach(javaOnly::remove);
		assertEquals(List.of("binary query vectors in Java",
				"per-request timeouts in Java; set timeout on the connection"), javaOnly);
		assertEquals(List.of("flagsNearest", "postFiltered"), code.refusals().stream()
				.filter(record -> record.host().equals("java") && javaOnly.contains(record.feature()))
				.map(record -> record.statement().getName()).sorted().toList());
	}

	@Test
	public void noCollectorOutsideStatementCode() {
		Refusals.vendor("milvus");
		Refusals.refused((Method) null, "a feature");
		Refusals.refused("a_method", "java", "a feature");
	}

	private static List<String> features(StatementCode.Code code, String host) {
		return code.refusals().stream().filter(record -> record.host().equals(host)).map(Refusals.Refusal::feature)
				.sorted().toList();
	}

	/** The refusal calls of a host in the folder's program files, or in its runtime library files when asked. */
	private static List<Call> scan(String host, Map<String, String> files, String folder, boolean runtimeLibrary) {
		List<Call> calls = new ArrayList<>();
		files.forEach((path, text) -> {
			String file = path.substring(path.lastIndexOf('/') + 1).toLowerCase(java.util.Locale.ROOT);
			if (!path.startsWith(folder) || file.contains("runtime") != runtimeLibrary) {
				return;
			}
			List<String> lines = text.lines().toList();
			for (int i = 0; i < lines.size(); i++) {
				Matcher matcher = CALLS.get(host).matcher(lines.get(i));
				while (matcher.find()) {
					calls.add(new Call(path, i + 1, unquote(matcher.group(1)), unquote(matcher.group(2))));
				}
			}
		});
		return calls;
	}

	private static List<Call> sorted(List<Call> calls) {
		return calls.stream().sorted(Comparator.comparing(Call::path).thenComparingInt(Call::line)
				.thenComparing(Call::vendor).thenComparing(Call::feature)).toList();
	}

	/** The value of a string literal in double or single quotes with backslash escapes. */
	private static String unquote(String literal) {
		StringBuilder value = new StringBuilder();
		for (int i = 1; i < literal.length() - 1; i++) {
			char c = literal.charAt(i);
			if (c != '\\' || i + 1 >= literal.length() - 1) {
				value.append(c);
				continue;
			}
			char next = literal.charAt(++i);
			switch (next) {
			case 'n' -> value.append('\n');
			case 't' -> value.append('\t');
			case 'r' -> value.append('\r');
			case 'b' -> value.append('\b');
			case 'f' -> value.append('\f');
			case '0' -> value.append('\0');
			case 'u' -> {
				if (i + 4 < literal.length() - 1 && literal.substring(i + 1, i + 5).matches("[0-9a-fA-F]{4}")) {
					value.append((char) Integer.parseInt(literal.substring(i + 1, i + 5), 16));
					i += 4;
				} else {
					value.append('u');
				}
			}
			default -> value.append(next);
			}
		}
		return value.toString();
	}
}
