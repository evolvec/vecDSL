package org.ftn.vecDSL.cli;

import java.io.IOException;
import java.io.UncheckedIOException;
import java.nio.charset.StandardCharsets;
import java.util.ArrayList;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Locale;
import java.util.Map;
import java.util.function.Supplier;

import org.eclipse.emf.common.util.URI;
import org.eclipse.emf.ecore.EAttribute;
import org.eclipse.emf.ecore.EObject;
import org.eclipse.emf.ecore.EStructuralFeature;
import org.eclipse.emf.ecore.resource.Resource;
import org.eclipse.xtext.resource.XtextResource;
import org.eclipse.xtext.resource.XtextResourceSet;
import org.eclipse.xtext.serializer.ISerializer;
import org.eclipse.xtext.serializer.sequencer.ITransientValueService;
import org.eclipse.xtext.validation.Issue;
import org.ftn.vecDSL.VecDSLRuntimeModule;
import org.ftn.vecDSL.editor.StatementCode;
import org.ftn.vecDSL.generator.Refusals;
import org.ftn.vecDSL.generator.VecDSLOutputConfigurationProvider;
import org.ftn.vecDSL.ir.IrReader;
import org.ftn.vecDSL.ir.IrSource;
import org.ftn.vecDSL.ir.IrWriter;
import org.ftn.vecDSL.vecDSL.Script;

import com.google.inject.Guice;
import com.google.inject.Module;
import com.google.inject.util.Modules;

/**
 * The {@code prepare} request of {@code vecdsl serve}: one program, loaded into a resource set of its own, checked for
 * one target the way the commands check it. The diagnostics are those of {@code vecdsl check} for the program with
 * {@code targets [t]} (the validator's issues, then the coverage warnings for t), the IR and its hash those of
 * {@code vecdsl ir} and {@code vecdsl ir --hash}, the statements those of {@code vecdsl explain --target t --json}, the
 * module the files of {@code vecdsl gen --target t --lang h}, generated through {@link StatementCode} (the generation
 * the language server runs, under its lock). The refusals are those the generator reports for that generation
 * ({@link Refusals}), each with its top-level statement and the place of its refusal call in the module.
 */
final class Preparation {

	/** The hosts a module is generated for, the values of {@code --lang} as the generators name them. */
	static final List<String> HOSTS = List.of("python", "typescript", "java");

	/** The URI of a program whose request names none (or names one the language does not recognize). */
	static final String DEFAULT_URI = "serve:/program" + Toolchain.EXTENSION;

	/** A request parameter that is missing or malformed: a JSON-RPC "invalid params" error. */
	static final class InvalidParams extends Exception {

		private static final long serialVersionUID = 1L;

		InvalidParams(String message) {
			super(message);
		}
	}

	/** A step of the toolchain that failed: the step and the cause, reported as VI000. */
	static final class Failure extends RuntimeException {

		private static final long serialVersionUID = 1L;

		Failure(String step, Throwable cause) {
			super(step + " failed: " + cause, cause);
		}
	}

	private final Toolchain toolchain;
	private ISerializer serializer;

	Preparation(Toolchain toolchain) {
		this.toolchain = toolchain;
	}

	/** The result object of a prepare request with the given params object. */
	Map<String, Object> prepare(Map<?, ?> params) throws InvalidParams {
		Object text = params.get("text");
		Object ir = params.get("ir");
		if ((text == null) == (ir == null)) {
			throw new InvalidParams("give exactly one of text (a string) and ir (an object)");
		}
		if (text != null && !(text instanceof String)) {
			throw new InvalidParams("text must be a string");
		}
		if (ir != null && !(ir instanceof Map)) {
			throw new InvalidParams("ir must be an object");
		}
		String target = string(params, "target", true);
		if (!VecDSLOutputConfigurationProvider.VENDORS.contains(target)) {
			throw new InvalidParams("unknown target '" + target + "'; targets: "
					+ String.join(", ", VecDSLOutputConfigurationProvider.VENDORS));
		}
		String host = host(string(params, "host", false));
		Object generateValue = params.get("generate");
		if (generateValue != null && !(generateValue instanceof Boolean)) {
			throw new InvalidParams("generate must be a boolean");
		}
		boolean generate = Boolean.TRUE.equals(generateValue);
		if (generate && host == null) {
			throw new InvalidParams("generate needs host");
		}
		String uri = string(params, "uri", false);

		String source = text != null ? (String) text : textOf((Map<?, ?>) ir);
		XtextResource resource = step("parsing", () -> parse(source, uri));
		Script script = Toolchain.script(resource);

		List<Issue> issues = new ArrayList<>(step("validation", () -> toolchain.validate(resource, false)));
		issues.addAll(step("coverage check", () -> TargetFindings.coverage(resource, script, target, toolchain.coverage())));
		boolean valid = Toolchain.errors(issues).isEmpty() && script != null;
		// a word of the targets line that is not a vendor id (null in the model, the validator's wf.targets.unknown)
		// excludes nothing, as in the language server's vecdsl/generate
		boolean admitted = script != null && TargetFindings.admits(script, target);

		Map<String, Object> result = new LinkedHashMap<>();
		result.put("uri", uri);
		result.put("target", target);
		result.put("host", host);
		result.put("admitted", admitted);
		result.put("diagnostics", issues.stream().map(Preparation::diagnostic).toList());
		Map<String, Object> document = null;
		String irHash = null;
		if (valid) {
			document = step("IR", () -> new IrWriter().document(script));
			irHash = Canonical.irHash(document);
		}
		result.put("ir", document);
		result.put("irHash", irHash);
		result.put("statements", !valid ? List.of()
				: step("explain", () -> ExplainCommand.explain(script, script.getMethods(), toolchain.coverage(),
						List.of(target))).stream().map(ExplainCommand.Statement::json).toList());
		if (valid && admitted && host != null) {
			StatementCode.Code code = step("generation for " + target + "/" + host,
					() -> TargetFindings.generate(resource, target, host));
			result.put("refusals", refusals(code.refusals()));
			if (generate) {
				result.put("module", module(code.files(), irHash, target, host));
			}
		} else {
			result.put("refusals", null);
		}
		if (ir != null) {
			result.put("text", source);
		}
		return result;
	}

	/** The host as the generators name it, from python, typescript, java or the --lang short forms py and ts. */
	static String host(String value) throws InvalidParams {
		if (value == null) {
			return null;
		}
		String host = GenerateCommand.LANGUAGES.get(value);
		if (host == null) {
			throw new InvalidParams("unknown host '" + value + "'; hosts: " + String.join(", ", HOSTS));
		}
		return host;
	}

	private static String string(Map<?, ?> params, String name, boolean required) throws InvalidParams {
		Object value = params.get(name);
		if (value == null) {
			if (required) {
				throw new InvalidParams(name + " is required");
			}
			return null;
		}
		if (!(value instanceof String string)) {
			throw new InvalidParams(name + " must be a string");
		}
		return string;
	}

	/**
	 * The text of an IR document: the model the IR reader rebuilds from it, written by the language's serializer (the
	 * text the round trip of {@code vecdsl ir --check} parses again).
	 */
	private String textOf(Map<?, ?> document) throws InvalidParams {
		Script script;
		try {
			script = new IrReader().read(document);
		} catch (RuntimeException e) {
			throw new InvalidParams("ir is not a vecDSL IR " + String.join(" or ", IrWriter.READS) + " document: "
					+ e.getMessage());
		}
		XtextResourceSet set = toolchain.injector().getInstance(XtextResourceSet.class);
		Resource holder = set.createResource(URI.createURI("serve:/ir" + Toolchain.EXTENSION));
		holder.getContents().add(script);
		try {
			return serializer().serialize(script);
		} catch (RuntimeException e) {
			throw new InvalidParams("ir could not be written as program text: " + e.getMessage());
		}
	}

	/**
	 * The language's serializer, except that an attribute the IR declares is written even when its value is the
	 * default: the validator and the generators test whether a clause is written in the text, so a declared default
	 * (for example {@code fusion rrf}) must stay in it.
	 */
	private ISerializer serializer() {
		if (serializer == null) {
			ITransientValueService standard = toolchain.injector().getInstance(ITransientValueService.class);
			Module declared = binder -> binder.bind(ITransientValueService.class)
					.toInstance(new DeclaredValues(standard));
			serializer = Guice.createInjector(Modules.override(new VecDSLRuntimeModule()).with(declared))
					.getInstance(ISerializer.class);
		}
		return serializer;
	}

	/** Transient values as the language decides them, with every attribute the IR declares kept. */
	private record DeclaredValues(ITransientValueService standard) implements ITransientValueService {

		@Override
		public ValueTransient isValueTransient(EObject semanticObject, EStructuralFeature feature) {
			if (feature instanceof EAttribute && !feature.isMany() && !feature.isTransient()
					&& IrSource.declared(semanticObject, feature)) {
				return ValueTransient.NO;
			}
			return standard.isValueTransient(semanticObject, feature);
		}

		@Override
		public ListTransient isListTransient(EObject semanticObject, EStructuralFeature feature) {
			return standard.isListTransient(semanticObject, feature);
		}

		@Override
		public boolean isValueInListTransient(EObject semanticObject, int index, EStructuralFeature feature) {
			return standard.isValueInListTransient(semanticObject, index, feature);
		}
	}

	private XtextResource parse(String text, String uri) {
		URI resourceUri = URI.createURI(DEFAULT_URI);
		if (uri != null) {
			try {
				URI given = URI.createURI(uri);
				if (Toolchain.EXTENSION.substring(1).equals(given.fileExtension())) {
					resourceUri = given;
				}
			} catch (IllegalArgumentException e) {
				// not a URI EMF accepts: the default URI is used, the response still echoes the given one
			}
		}
		try {
			return toolchain.parse(text, resourceUri);
		} catch (IOException e) {
			throw new UncheckedIOException(e);
		}
	}

	/** An issue as the diagnostics documents of {@code vecdsl check --json} write it, with its own severity. */
	static Map<String, Object> diagnostic(Issue issue) {
		Map<String, Object> entry = new LinkedHashMap<>();
		entry.put("severity", issue.getSeverity().name().toLowerCase(Locale.ROOT));
		entry.put("code", issue.getCode());
		entry.put("message", issue.getMessage());
		entry.put("line", issue.getLineNumber());
		entry.put("column", issue.getColumn());
		return entry;
	}

	/**
	 * One entry per refusal the generator reported for the module ({@link StatementCode.Code#refusals()}): the top-level
	 * statement (label, or #position as explain names an unlabeled statement, and its 0-based index), the vendor, the
	 * feature, the message the runtime raises, the file and the 1-based line of the refusal call.
	 */
	private static List<Object> refusals(List<Refusals.Refusal> refusals) {
		List<Object> entries = new ArrayList<>();
		for (Refusals.Refusal refusal : refusals) {
			Map<String, Object> entry = new LinkedHashMap<>();
			entry.put("statement", refusal.statement().getName() == null ? "#" + (refusal.index() + 1)
					: refusal.statement().getName());
			entry.put("index", refusal.index());
			entry.put("vendor", refusal.vendor());
			entry.put("feature", refusal.feature());
			entry.put("message", refusal.message());
			entry.put("path", refusal.path());
			entry.put("line", refusal.line());
			entries.add(entry);
		}
		return entries;
	}

	/** The module: the files in the order the generators write them, and their manifest. */
	private static Map<String, Object> module(Map<String, String> files, String irHash, String target, String host) {
		List<Object> list = new ArrayList<>();
		Map<String, byte[]> bytes = new LinkedHashMap<>();
		files.forEach((path, content) -> {
			Map<String, Object> file = new LinkedHashMap<>();
			file.put("path", path);
			file.put("content", content);
			list.add(file);
			bytes.put(path, content.getBytes(StandardCharsets.UTF_8));
		});
		Map<String, Object> module = new LinkedHashMap<>();
		module.put("files", list);
		module.put("manifest", Manifest.of(irHash, target, host, bytes));
		return module;
	}

	/** Runs one toolchain step; a failure becomes a {@link Failure} that names the step. */
	private static <T> T step(String name, Supplier<T> step) {
		try {
			return step.get();
		} catch (RuntimeException | LinkageError | StackOverflowError e) {
			throw new Failure(name, e);
		}
	}
}
