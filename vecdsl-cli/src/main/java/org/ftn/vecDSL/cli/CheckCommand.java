package org.ftn.vecDSL.cli;

import java.io.IOException;
import java.io.PrintStream;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.ArrayList;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Locale;
import java.util.Map;
import java.util.Set;
import java.util.TreeSet;

import org.eclipse.xtext.diagnostics.Severity;
import org.eclipse.xtext.resource.XtextResource;
import org.eclipse.xtext.validation.Issue;
import org.ftn.vecDSL.coverage.CapabilityMatrix;
import org.ftn.vecDSL.editor.CoverageCheck;
import org.ftn.vecDSL.generator.VecDSLOutputConfigurationProvider;
import org.ftn.vecDSL.ir.Json;
import org.ftn.vecDSL.ir.VecDSLIr;
import org.ftn.vecDSL.vecDSL.Script;

/**
 * {@code vecdsl check}: parse and validate programs. Prints {@code file:line:column: severity code message} for every
 * issue, the editor's coverage warnings included, then for each engine that refuses a construct a link to these constructs
 * in the Capability Matrix; {@code --json} prints the diagnostics document of
 * spec/conformance/&lt;name&gt;/diagnostics.json (errors only, as {@link VecDSLIr#diagnostics} writes it). With
 * {@code --target} the findings of each target ({@link TargetFindings}) take the place of the coverage warnings of the
 * targets line, and {@code --json} prints every finding with its severity.
 */
final class CheckCommand implements Command {

	static final String JSON = "--json";
	static final String OUTPUT = "--output";
	static final String NO_COVERAGE = "--no-coverage";
	static final String TARGET = "--target";

	private final Toolchain toolchain;
	private final PrintStream out;

	CheckCommand(Toolchain toolchain, PrintStream out) {
		this.toolchain = toolchain;
		this.out = out;
	}

	@Override
	public Args.Spec spec() {
		return Args.Spec.of(Set.of(JSON, NO_COVERAGE), Set.of(OUTPUT, TARGET)).alias("-o", OUTPUT);
	}

	@Override
	public String usage() {
		return "vecdsl check <files or folders> [--no-coverage | --target <vendor,...>] [--json [-o <folder>]]";
	}

	@Override
	public int run(Args args) throws IOException, UsageException {
		List<Path> programs = Toolchain.programs(args.operands(1, Integer.MAX_VALUE, "program files or folders"));
		if (programs.isEmpty()) {
			throw new UsageException("no " + Toolchain.EXTENSION + " files in " + String.join(" ", args.operands()));
		}
		boolean json = args.flag(JSON);
		Path folder = args.option(OUTPUT) == null ? null : Path.of(args.option(OUTPUT));
		if (folder != null && !json) {
			throw new UsageException(OUTPUT + " is used with " + JSON);
		}
		List<String> targets = args.list(TARGET);
		for (String target : targets) {
			if (!VecDSLOutputConfigurationProvider.VENDORS.contains(target)) {
				throw new UsageException("unknown target '" + target + "'");
			}
		}
		if (!targets.isEmpty() && args.flag(NO_COVERAGE)) {
			throw new UsageException(NO_COVERAGE + " leaves out what " + TARGET + " asks for");
		}
		if (json && folder == null && programs.size() > 1) {
			throw new UsageException(JSON + " with several programs needs " + OUTPUT + " <folder>");
		}
		if (folder != null) {
			Files.createDirectories(folder);
		}
		int errors = 0;
		int warnings = 0;
		for (Path program : programs) {
			XtextResource resource = toolchain.load(program);
			List<Issue> issues = new ArrayList<>(toolchain.validate(resource, targets.isEmpty() && !args.flag(NO_COVERAGE)));
			Script script = Toolchain.script(resource);
			boolean valid = Toolchain.errors(issues).isEmpty() && script != null;
			for (String target : targets) {
				issues.addAll(valid ? TargetFindings.of(resource, script, target, toolchain.coverage())
						: TargetFindings.coverage(resource, script, target, toolchain.coverage()));
			}
			List<Issue> programErrors = Toolchain.errors(issues);
			errors += programErrors.size();
			warnings += (int) issues.stream().filter(issue -> issue.getSeverity() == Severity.WARNING).count();
			if (!json) {
				issues.forEach(issue -> out.println(line(program, issue)));
				links(issues).forEach(link -> out.println("see " + link));
			} else if (folder == null) {
				out.print(document(issues, programErrors, targets));
			} else {
				Path document = folder.resolve(
						program.getFileName().toString().replaceFirst("\\.vecDSL$", "") + ".json");
				Files.writeString(document, document(issues, programErrors, targets), StandardCharsets.UTF_8);
			}
		}
		if (!json || folder != null) {
			out.println(programs.size() + (programs.size() == 1 ? " program, " : " programs, ") + errors
					+ (errors == 1 ? " error, " : " errors, ") + warnings + (warnings == 1 ? " warning" : " warnings"));
		}
		return errors == 0 ? Vecdsl.OK : Vecdsl.FINDINGS;
	}

	/** The conformance document of the errors; with targets, every finding with its severity. */
	private static String document(List<Issue> issues, List<Issue> errors, List<String> targets) {
		if (targets.isEmpty()) {
			return VecDSLIr.diagnostics(errors);
		}
		Map<String, Object> document = new LinkedHashMap<>();
		document.put("targets", targets);
		document.put("diagnostics", issues.stream().map(Preparation::diagnostic).toList());
		return Json.write(document);
	}

	/** One link per engine that does not support a construct of the program, in the order of the issues. */
	static List<String> links(List<Issue> issues) {
		Map<String, Set<String>> unsupported = new LinkedHashMap<>();
		for (Issue issue : issues) {
			if (CoverageCheck.UNSUPPORTED.equals(issue.getCode())) {
				unsupported.computeIfAbsent(issue.getData()[0], vendor -> new TreeSet<>()).add(issue.getData()[2]);
			}
		}
		return unsupported.entrySet().stream().map(entry -> CapabilityMatrix.link(entry.getKey(), entry.getValue())).toList();
	}

	static String line(Path program, Issue issue) {
		String code = issue.getCode() == null ? "-" : issue.getCode();
		return program + ":" + issue.getLineNumber() + ":" + issue.getColumn() + ": "
				+ issue.getSeverity().name().toLowerCase(Locale.ROOT) + " " + code + " " + issue.getMessage();
	}
}
