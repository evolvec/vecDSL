package org.ftn.vecDSL.resource;

import java.util.List;

import org.eclipse.emf.ecore.resource.Resource;
import org.eclipse.xtext.linking.lazy.LazyLinkingResource;
import org.eclipse.xtext.nodemodel.INode;
import org.ftn.vecDSL.validation.UnknownTargets;
import org.ftn.vecDSL.vecDSL.Script;

/**
 * The language's resource: Xtext's lazily linking resource, except that a word in the 'targets' list that is not a
 * vendor id gets no syntax error. The validator reports it instead, naming the word ({@link UnknownTargets}).
 */
public class VecDSLResource extends LazyLinkingResource {

	@Override
	protected void addSyntaxDiagnostic(List<Resource.Diagnostic> diagnostics, INode node) {
		if (getParseResult() != null && getParseResult().getRootASTElement() instanceof Script script
				&& UnknownTargets.covers(script, node)) {
			return;
		}
		super.addSyntaxDiagnostic(diagnostics, node);
	}
}
