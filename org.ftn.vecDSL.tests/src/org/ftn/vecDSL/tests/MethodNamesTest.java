package org.ftn.vecDSL.tests;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertTrue;

import java.util.ArrayList;
import java.util.LinkedHashSet;
import java.util.List;
import java.util.Set;
import java.util.regex.Matcher;
import java.util.regex.Pattern;

import javax.lang.model.SourceVersion;

import org.eclipse.xtext.resource.XtextResource;
import org.eclipse.xtext.testing.InjectWith;
import org.eclipse.xtext.testing.extensions.InjectionExtension;
import org.eclipse.xtext.testing.util.ParseHelper;
import org.eclipse.xtext.util.CancelIndicator;
import org.ftn.vecDSL.editor.StatementCode;
import org.ftn.vecDSL.generator.VecDSLOutputConfigurationProvider;
import org.ftn.vecDSL.vecDSL.Script;
import org.junit.jupiter.api.DynamicTest;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.TestFactory;
import org.junit.jupiter.api.extension.ExtendWith;

import com.google.inject.Inject;

/**
 * A statement's name becomes a method of the generated class. A name the host language reserves (raise, class) or the
 * class declares itself (client, close) gets an underscore, in the definition and in every call; otherwise the
 * generated file does not compile, or the statement replaces the member.
 */
@ExtendWith(InjectionExtension.class)
@InjectWith(VecDSLInjectorProvider.class)
public class MethodNamesTest {

	private static final List<String> PYTHON = List.of("and", "as", "assert", "async", "await", "break", "class", "continue", "def",
			"del", "elif", "else", "except", "finally", "for", "from", "global", "if", "import", "in", "is", "lambda", "nonlocal",
			"not", "or", "pass", "raise", "return", "try", "while", "with", "yield");
	private static final List<String> JAVA = List.of("abstract", "assert", "boolean", "break", "byte", "case", "catch", "char", "class",
			"const", "continue", "default", "do", "double", "else", "enum", "extends", "final", "finally", "float", "for", "goto", "if",
			"implements", "import", "instanceof", "int", "interface", "long", "native", "new", "package", "private", "protected",
			"public", "return", "short", "static", "strictfp", "super", "switch", "synchronized", "this", "throw", "throws",
			"transient", "try", "void", "volatile", "while");
	private static final List<String> MEMBERS = List.of("client", "close");

	@Inject
	private ParseHelper<Script> parseHelper;

	private XtextResource program(List<String> names) throws Exception {
		StringBuilder text = new StringBuilder("""
				script names
				version "1.0"

				makeItems: create collection items {
				    primary id
				    field id type int
				    vector-field v type float_vector dim 2 metric cosine
				}
				""");
		names.forEach(name -> text.append(name).append(": count in items\n"));
		return (XtextResource) parseHelper.parse(text).eResource();
	}

	/** The words of a list the grammar takes as a statement name. */
	private List<String> usable(List<String> words) throws Exception {
		List<String> usable = new ArrayList<>();
		for (String word : words) {
			if (program(List.of(word)).getErrors().isEmpty()) {
				usable.add(word);
			}
		}
		return usable;
	}

	@Test
	public void theListsHoldNamesAProgramCanUse() throws Exception {
		assertTrue(usable(PYTHON).containsAll(List.of("raise", "class", "return", "while")), "Python");
		assertTrue(usable(JAVA).containsAll(List.of("class", "return", "switch", "throw")), "Java");
		assertEquals(MEMBERS, usable(MEMBERS));
	}

	@TestFactory
	public List<DynamicTest> pythonMethodsKeepReservedWordsAndMembers() throws Exception {
		List<String> names = names(PYTHON);
		XtextResource resource = program(names);
		assertEquals(List.of(), resource.getErrors());
		return VecDSLOutputConfigurationProvider.VENDORS.stream().map(vendor -> DynamicTest.dynamicTest(vendor, () -> {
			String code = program(resource, vendor, "python");
			List<String> problems = new ArrayList<>();
			for (String name : names) {
				if (occurrences(code, "def " + name + "\\(") != (name.equals("close") ? 1 : 0)) {
					problems.add("def " + name);
				}
				if (occurrences(code, "def " + name + "_\\(self") != 1) {
					problems.add("no def " + name + "_");
				}
				if (occurrences(code, "\"" + name + "_?\": program\\." + name + "_\\(") != 1) {
					problems.add("run does not call " + name + "_");
				}
			}
			assertEquals(List.of(), problems);
		})).toList();
	}

	@TestFactory
	public List<DynamicTest> javaMethodsKeepReservedWordsAndMembers() throws Exception {
		List<String> names = names(JAVA);
		XtextResource resource = program(names);
		assertEquals(List.of(), resource.getErrors());
		return VecDSLOutputConfigurationProvider.VENDORS.stream().map(vendor -> DynamicTest.dynamicTest(vendor, () -> {
			String code = program(resource, vendor, "java");
			Matcher methods = Pattern.compile("(?m)^\\s+public (?:static )?[\\w.<>, ?\\[\\]]+ (\\w+)\\([^)]*\\)[^;{]*\\{").matcher(code);
			List<String> declared = new ArrayList<>();
			while (methods.find()) {
				declared.add(methods.group(1));
			}
			List<String> problems = new ArrayList<>();
			for (String name : declared) {
				if (SourceVersion.isKeyword(name)) {
					problems.add("method " + name);
				}
			}
			for (String name : names) {
				if (declared.stream().filter((name + "_")::equals).count() != 1) {
					problems.add("no method " + name + "_");
				}
				if (occurrences(code, "program\\." + name + "_\\(") != 1) {
					problems.add("run does not call " + name + "_");
				}
			}
			assertEquals(List.of(), problems, declared.toString());
		})).toList();
	}

	private List<String> names(List<String> reserved) throws Exception {
		Set<String> names = new LinkedHashSet<>(usable(reserved));
		names.addAll(MEMBERS);
		return List.copyOf(names);
	}

	/** The program file of a vendor in a language: the one file with the class of the program. */
	private static String program(XtextResource resource, String vendor, String language) {
		List<String> files = StatementCode.generate(resource, null, vendor, language, CancelIndicator.NullImpl).files().values().stream()
				.filter(text -> Pattern.compile("(?m)^(export )?(public )?(final )?class Names\\b|public (final )?class Names\\b").matcher(text).find()).toList();
		assertEquals(1, files.size(), vendor + " " + language);
		return files.get(0);
	}

	private static int occurrences(String text, String pattern) {
		return (int) Pattern.compile(pattern).matcher(text).results().count();
	}

	/**
	 * A method of the class hides every statically imported function of its name, so the calls of such a function name the runtime class. The
	 * statement keeps its name, except one that java.lang.Object declares with another result.
	 */
	@TestFactory
	public List<DynamicTest> aStatementNamedLikeARuntimeFunctionHidesNoCall() throws Exception {
		return VecDSLOutputConfigurationProvider.VENDORS.stream().map(vendor -> DynamicTest.dynamicTest(vendor, () -> {
			String plain = program(program(List.of("first")), vendor, "java");
			Matcher call = Pattern.compile("(?<![.\\w])(\\w+)\\(this\\.client|(?<![.\\w])(\\w+)\\(client[,)]").matcher(plain);
			List<String> hidden = new ArrayList<>();
			while (call.find()) {
				String name = call.group(1) == null ? call.group(2) : call.group(1);
				if (!hidden.contains(name) && !SourceVersion.isKeyword(name) && !List.of("args", "run", "Names", "connect").contains(name)) hidden.add(name);
			}
			hidden = usable(hidden);
			List<String> names = new ArrayList<>(hidden);
			names.addAll(List.of("args", "hashCode"));
			String code = program(program(names), vendor, "java");
			List<String> problems = new ArrayList<>();
			for (String name : names.subList(0, names.size() - 1)) {
				String method = occurrences(code, "public \\S.* " + name + "\\(\\)") == 1 ? name : name + "_";
				if (occurrences(code, "program\\." + method + "\\(\\)") != 1) problems.add("run does not call " + name);
				if (method.equals(name) && occurrences(code, "(?<![.\\w])" + name + "\\([^)]") != 0) problems.add("an unqualified call of " + name);
			}
			if (occurrences(code, "public \\S.* hashCode_\\(\\)") != 1 || occurrences(code, "program\\.hashCode_\\(\\)") != 1) problems.add("hashCode");
			assertEquals(List.of(), problems, code);
		})).toList();
	}

	@TestFactory
	public List<DynamicTest> typeScriptMethodsKeepTheMembersOfTheClass() throws Exception {
		XtextResource resource = program(List.of("client", "close", "constructor"));
		return VecDSLOutputConfigurationProvider.VENDORS.stream().map(vendor -> DynamicTest.dynamicTest(vendor, () -> {
			String code = program(resource, vendor, "typescript");
			for (String name : List.of("client", "close", "constructor")) {
				assertEquals(1, occurrences(code, "(?m)^\\s*(async )?" + name + "_\\(\\)"), name + "\n" + code);
				assertEquals(1, occurrences(code, "program\\." + name + "_\\(\\)"), name);
			}
		})).toList();
	}
}
