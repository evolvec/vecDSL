package org.ftn.vecDSL.validation;

import java.util.ArrayList;
import java.util.List;

import org.eclipse.xtext.nodemodel.INode;
import org.eclipse.xtext.nodemodel.util.NodeModelUtils;
import org.ftn.vecDSL.vecDSL.Script;
import org.ftn.vecDSL.vecDSL.VecDSLPackage;

/**
 * The entries of a script's 'targets' list that name no vendor id of the grammar, for example {@code duckdb} in
 * {@code targets [duckdb]}. The parser cannot read such a word as a VendorId: it reports a syntax error on it and leaves
 * the entry null. {@link VecDSLValidator} reports each such entry as {@link VecDSLValidator#TARGETS_UNKNOWN}, naming the
 * word, and {@link org.ftn.vecDSL.resource.VecDSLResource} leaves out the parser's error on that word, so that the
 * editor, the language server and vecdsl-cli show one validation error at the targets line.
 */
public final class UnknownTargets {

	/** One entry: its index in the list, the node the parser built for it, and the word as written. */
	public record Entry(int index, INode node, String word) {
	}

	private UnknownTargets() {
	}

	/**
	 * The entries the parser left null, with their nodes; none when the list and its nodes do not pair up one to one,
	 * which only a damaged list (a missing bracket or comma) gives, and which keeps its syntax errors.
	 */
	public static List<Entry> of(Script script) {
		List<Entry> entries = new ArrayList<>();
		List<String> targets = script.getTargets();
		if (!targets.contains(null)) {
			return entries;
		}
		List<INode> nodes = NodeModelUtils.findNodesForFeature(script, VecDSLPackage.eINSTANCE.getScript_Targets());
		if (nodes.size() != targets.size()) {
			return entries;
		}
		for (int i = 0; i < targets.size(); i++) {
			if (targets.get(i) == null) {
				entries.add(new Entry(i, nodes.get(i), NodeModelUtils.getTokenText(nodes.get(i))));
			}
		}
		return entries;
	}

	/** Whether a syntax error node lies on an entry the validator reports. */
	public static boolean covers(Script script, INode error) {
		for (Entry entry : of(script)) {
			int start = entry.node().getTotalOffset();
			if (start <= error.getOffset() && error.getOffset() < entry.node().getTotalEndOffset()) {
				return true;
			}
		}
		return false;
	}
}
