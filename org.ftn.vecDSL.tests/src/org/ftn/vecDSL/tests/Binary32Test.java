package org.ftn.vecDSL.tests;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertTrue;

import java.io.IOException;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.ArrayList;
import java.util.List;
import java.util.regex.Matcher;
import java.util.regex.Pattern;
import java.util.stream.Stream;

import org.eclipse.emf.ecore.EObject;
import org.eclipse.xtext.resource.XtextResource;
import org.eclipse.xtext.testing.InjectWith;
import org.eclipse.xtext.testing.extensions.InjectionExtension;
import org.eclipse.xtext.testing.util.ParseHelper;
import org.eclipse.xtext.util.CancelIndicator;
import org.ftn.vecDSL.editor.StatementCode;
import org.ftn.vecDSL.generator.code.Literals;
import org.ftn.vecDSL.vecDSL.NumberLit;
import org.ftn.vecDSL.vecDSL.Script;
import org.junit.jupiter.api.DynamicTest;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.TestFactory;
import org.junit.jupiter.api.extension.ExtendWith;

import com.google.inject.Inject;

/**
 * A number written to or compared with a {@code float} field is
 * rendered as the nearest binary32 value, in every generator, through the shared literal rendering.
 */
@ExtendWith(InjectionExtension.class)
@InjectWith(VecDSLInjectorProvider.class)
public class Binary32Test {

	static final List<String> VENDORS = List.of("chroma", "duckdb", "elasticsearch", "lancedb", "milvus", "mongodb",
			"opensearch", "oracledb", "pgvector", "pinecone", "qdrant", "redis", "vespa", "weaviate");

	/** binary32(0.1) and binary32(-35.781) as their shortest round-trip decimals (Double.toString of the widened float). */
	static final String TENTH = Double.toString((double) 0.1f);
	static final String R2 = Double.toString((double) -35.781f);

	@Inject
	private ParseHelper<Script> parseHelper;

	private XtextResource program(String vendor, String statements) throws Exception {
		String demo = Files.readString(Path.of("../spec/conformance/" + vendor + "_demo/program.vecDSL"), StandardCharsets.UTF_8);
		XtextResource resource = (XtextResource) parseHelper.parse(demo + "\n" + statements + "\n").eResource();
		assertEquals(List.of(), resource.getErrors(), vendor);
		return resource;
	}

	private static String python(XtextResource resource, String vendor) {
		StatementCode.Code code = StatementCode.generate(resource, null, vendor, "python", CancelIndicator.NullImpl);
		return String.join("\n", code.files().values());
	}

	/** The literal of a write and of a comparison with the float field price, on every target, in Python. */
	@TestFactory
	public Stream<DynamicTest> floatLiteralsAreBinary32OnEveryTarget() {
		return VENDORS.stream().map(vendor -> DynamicTest.dynamicTest(vendor, () -> {
			XtextResource resource = program(vendor, "sf2bWrite: update products set { price: 0.1 } ids [1]\n"
					+ "sf2bCompare: vector-search in products top 3 query vector [0.9, 0.1, 0.0, 0.1] using embedding "
					+ "output [title] where price gt -35.781");
			String text = python(resource, vendor);
			assertTrue(text.contains(TENTH), vendor + ": the written 0.1 is not the binary32 value " + TENTH);
			assertTrue(text.contains(R2), vendor + ": the compared -35.781 is not the binary32 value " + R2);
			assertFalse(Pattern.compile("(?<![\\d.])-35\\.781(?!\\d)").matcher(text).find(), vendor + ": a binary64 -35.781 remains");
		}));
	}

	/** The contexts of written, compared, listed, between, default, decay origin; and what stays binary64. */
	@Test
	public void theContextsOfTheRule() throws Exception {
		String text = "script s\nparam p : float = 0.1\nparam q : vector = [0.1, 0.2]\n"
				+ "c: create collection k {\n primary id\n field id type int\n field f type float default 0.1\n"
				+ " field d type double default 0.1\n field a type array element-type float\n field t type varchar\n"
				+ " vector-field v type float_vector dim 2 metric cosine\n}\n"
				+ "w: insert into k values [ { id: 1, f: 0.1, d: 0.1, a: [0.1, 0.2], v: [0.1, 0.2] } ]\n"
				+ "r: count in k where f in [0.1, 0.2] and f between 0.1 to 0.3 and d gt 0.1 and t eq \"0.1\"\n";
		XtextResource resource = (XtextResource) parseHelper.parse(text).eResource();
		assertEquals(List.of(), resource.getErrors());
		List<String> found = new ArrayList<>();
		for (EObject object : (Iterable<EObject>) () -> resource.getAllContents()) {
			if (object instanceof NumberLit n) {
				found.add(n.eContainer().eClass().getName() + ":" + (Literals.binary32(n) ? "32" : "64"));
			}
		}
		assertEquals(List.of(
				"Parameter:32", "ListLit:64", "ListLit:64",           // p float default; q vector default
				"PayloadField:32", "PayloadField:64",                  // f default; d default
				"RecordEntry:64", "RecordEntry:32", "RecordEntry:64",  // id, f, d
				"ListLit:32", "ListLit:32", "ListLit:64", "ListLit:64", // a items, v items
				"ListLit:32", "ListLit:32", "Predicate:32", "Predicate:32", "Predicate:64"), found); // in list, between, d gt
		assertEquals(0.10000000149011612, (double) 0.1f);
	}

	/**
	 * Architecture: a generator renders a number literal only through Literals.number (or Literals.of and
	 * Py.literal, which call it): no other generator file reads the value of a NumberLit for its text.
	 */
	@Test
	public void numberLiteralsAreRenderedInOnePlace() throws IOException {
		Pattern read = Pattern.compile("NumberLit\\)?\\s*\\)?\\.(value|getValue\\(\\))|NumberLit:\\s*[\\w.]+\\((\\w+)\\.value\\)");
		List<String> offending = new ArrayList<>();
		try (Stream<Path> files = Files.walk(Path.of("../org.ftn.vecDSL/src/org/ftn/vecDSL/generator"))) {
			for (Path file : files.filter(p -> p.toString().endsWith(".xtend") || p.toString().endsWith(".java")).toList()) {
				List<String> lines = Files.readAllLines(file, StandardCharsets.UTF_8);
				for (int i = 0; i < lines.size(); i++) {
					String line = lines.get(i);
					Matcher m = read.matcher(line);
					if (m.find() && !file.endsWith("Literals.java") && !ALLOWED.matcher(line).find()) {
						offending.add(file.getFileName() + ":" + (i + 1) + ": " + line.strip());
					}
				}
			}
		}
		assertEquals(List.of(), offending);
	}

	/** Reads of a NumberLit that are not a field value: a ttl, a vendor setting, a bit of a binary vector, a document id. */
	static final Pattern ALLOWED = Pattern.compile("ttl|seconds|num_threads|explore|setting|bits|extension parameter|"
			+ "PgvectorSql.number\\(value.value\\)|RedisIndex.number\\(value.value\\)|entry\\.value|"
			+ "(Elasticsearch|OpenSearch)Filter.number\\(\\(v as NumberLit\\).value\\)");
}
