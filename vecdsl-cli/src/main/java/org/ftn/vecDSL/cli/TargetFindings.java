package org.ftn.vecDSL.cli;

import java.util.ArrayList;
import java.util.LinkedHashMap;
import java.util.LinkedHashSet;
import java.util.List;
import java.util.Map;
import java.util.Set;

import org.eclipse.emf.ecore.EObject;
import org.eclipse.xtext.diagnostics.Severity;
import org.eclipse.xtext.nodemodel.ICompositeNode;
import org.eclipse.xtext.nodemodel.util.NodeModelUtils;
import org.eclipse.xtext.resource.XtextResource;
import org.eclipse.xtext.util.CancelIndicator;
import org.eclipse.xtext.util.LineAndColumn;
import org.eclipse.xtext.validation.CheckType;
import org.eclipse.xtext.validation.Issue;
import org.ftn.vecDSL.coverage.CoverageEntry;
import org.ftn.vecDSL.coverage.CoverageIndex;
import org.ftn.vecDSL.editor.CoverageIssues;
import org.ftn.vecDSL.editor.StatementCode;
import org.ftn.vecDSL.editor.TargetStatus;
import org.ftn.vecDSL.editor.VendorStatus;
import org.ftn.vecDSL.generator.Refusals;
import org.ftn.vecDSL.vecDSL.Method;
import org.ftn.vecDSL.vecDSL.Script;

/**
 * What one target does not do for a program. {@code vecdsl check --target} and the prepare of {@link Preparation} take
 * their findings from here, so a program is judged alike by both: the constructs whose coverage row is unsupported
 * (VC001 of VDBC), those whose row is pending (VC002) and the statements the target's generator refuses (VC003).
 */
final class TargetFindings {

	/** A construct whose coverage row is pending. */
	static final String PENDING = "vecdsl.coverage.pending";
	/** A statement the target's generator refuses. */
	static final String REFUSED = "vecdsl.generator.refused";
	/** The program's targets line leaves the target out (VC004 of VDBC). */
	static final String EXCLUDED = "vecdsl.targets.excluded";

	private TargetFindings() {
	}

	/** Whether the targets line admits the target; a word of it that is no vendor id excludes nothing. */
	static boolean admits(Script script, String target) {
		List<String> named = TargetStatus.targets(script);
		return named.isEmpty() || named.contains(target);
	}

	/**
	 * The coverage warnings of the program as if its targets list were [target]: the list is replaced for the check and
	 * restored afterwards, so that line numbers stay those of the given text.
	 */
	static List<Issue> coverage(XtextResource resource, Script script, String target, CoverageIndex index) {
		if (script == null) {
			return List.of();
		}
		List<String> declared = new ArrayList<>(script.getTargets());
		try {
			script.getTargets().clear();
			script.getTargets().add(target);
			return CoverageIssues.issues(resource, index);
		} finally {
			script.getTargets().clear();
			script.getTargets().addAll(declared);
		}
	}

	/** The code of the program for the target and a host (every host for null), with the generator's refusals. */
	static StatementCode.Code generate(XtextResource resource, String target, String host) {
		return StatementCode.generate(resource, null, target, host, CancelIndicator.NullImpl);
	}

	/**
	 * Every finding of a program without errors for the target, in the order prepare gives them: coverage warnings, then
	 * per statement its pending constructs and its refusals. A refusal of only some hosts names them.
	 */
	static List<Issue> of(XtextResource resource, Script script, String target, CoverageIndex index) {
		List<Issue> issues = new ArrayList<>(coverage(resource, script, target, index));
		if (!admits(script, target)) {
			issues.add(issue(script, Severity.ERROR, EXCLUDED, "the program's targets [ "
					+ String.join(", ", TargetStatus.targets(script)) + " ] do not include " + target));
			return issues;
		}
		Map<Integer, Map<String, Set<String>>> refused = new LinkedHashMap<>();
		Set<String> hosts = new LinkedHashSet<>();
		StatementCode.Code code = generate(resource, target, null);
		for (String host : Refusals.HOSTS) {
			if (code.files().keySet().stream().anyMatch(path -> path.startsWith(target + "/" + host + "/"))) {
				hosts.add(host);
			}
		}
		for (Refusals.Refusal refusal : code.refusals()) {
			refused.computeIfAbsent(refusal.index(), key -> new LinkedHashMap<>())
					.computeIfAbsent(refusal.feature(), key -> new LinkedHashSet<>()).add(refusal.host());
		}
		List<ExplainCommand.Statement> explained = ExplainCommand.explain(script, script.getMethods(), index,
				List.of(target));
		for (int i = 0; i < script.getMethods().size(); i++) {
			Method statement = script.getMethods().get(i);
			Set<String> pending = new LinkedHashSet<>();
			for (TargetStatus construct : explained.get(i).constructs()) {
				for (VendorStatus vendor : construct.vendors()) {
					CoverageEntry entry = vendor.entry();
					if (entry != null && entry.isGenerationPending() && pending.add(entry.construct())) {
						issues.add(issue(statement, Severity.WARNING, PENDING, "pending on " + target + ": "
								+ entry.construct() + "; " + entry.reason()));
					}
				}
			}
			refused.getOrDefault(i, Map.of()).forEach((feature, in) -> issues.add(issue(statement, Severity.WARNING, REFUSED,
					"refused on " + target + (in.containsAll(hosts) ? "" : " in " + String.join(", ", in)) + ": " + feature)));
		}
		return issues;
	}

	private static Issue issue(EObject object, Severity severity, String code, String message) {
		Issue.IssueImpl issue = new Issue.IssueImpl();
		issue.setSeverity(severity);
		issue.setType(CheckType.FAST);
		issue.setCode(code);
		issue.setMessage(message);
		ICompositeNode node = NodeModelUtils.getNode(object);
		if (node != null) {
			LineAndColumn start = NodeModelUtils.getLineAndColumn(node, node.getOffset());
			issue.setOffset(node.getOffset());
			issue.setLength(node.getLength());
			issue.setLineNumber(start.getLine());
			issue.setColumn(start.getColumn());
		}
		return issue;
	}
}
