package org.ftn.vecDSL.editor;

import java.util.ArrayList;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.Set;
import java.util.stream.Collectors;

import org.eclipse.emf.ecore.EObject;
import org.eclipse.xtext.resource.XtextResource;
import org.eclipse.xtext.util.CancelIndicator;
import org.ftn.vecDSL.coverage.CoverageEntry;
import org.ftn.vecDSL.coverage.ConstructIds;
import org.ftn.vecDSL.coverage.CoverageStatus;
import org.ftn.vecDSL.generator.Concealments;
import org.ftn.vecDSL.generator.Concealments.Concealment;
import org.ftn.vecDSL.util.ModelUtil;
import org.ftn.vecDSL.vecDSL.HybridLeg;
import org.ftn.vecDSL.vecDSL.Method;
import org.ftn.vecDSL.vecDSL.Prefetch;
import org.ftn.vecDSL.vecDSL.QueryMethod;
import org.ftn.vecDSL.vecDSL.Script;
import org.ftn.vecDSL.vecDSL.SearchParams;
import org.ftn.vecDSL.vecDSL.VectorIndex;

/**
 * The written search parameters a target does not apply, per statement: the
 * statement's {@code params}, {@code prefetches} or {@code legs} row is concealed for that statement on that target, with
 * the parameters and their reasons added to the row's reason. Shared by {@code vecdsl explain} and the prepare of VDBC,
 * whose concealed policy then reports the row as it reports any concealed row (VDBC SPEC section 4: provenance under
 * allow, VC006 under warn, a refusal under deny).
 */
public final class ConcealedParameters {

	/** The host language whose generation is used to find the parameters: the mapping is the same in every host. */
	static final String HOST = "python";

	private static final String GROUP_BY = "groupBy";

	private static final String FUSION = "fusion";

	private ConcealedParameters() {
	}

	/**
	 * The concealed parameters of each statement (by 0-based index) for one target; statements the generator refuses
	 * have none (their refusal is reported instead). Empty without a generation when no statement writes a search
	 * parameter or a stage weight.
	 */
	public static Map<Integer, List<Concealment>> of(XtextResource resource, String target) {
		if (resource == null || resource.getContents().isEmpty()
				|| !(resource.getContents().get(0) instanceof Script script) || !writesParameters(script)) {
			return Map.of();
		}
		StatementCode.Code code;
		// the target asked about is generated whatever the program's targets line names: `vecdsl explain
		// --target t` and the prepare of a program whose targets line is [ t ] must report the same statuses
		List<String> declared = new ArrayList<>(script.getTargets());
		try {
			script.getTargets().clear();
			script.getTargets().add(target);
			code = StatementCode.generate(resource, null, target, HOST, CancelIndicator.NullImpl);
		} catch (RuntimeException failure) {
			// a generator failure is reported by the generation step itself (VDBC D20); explain is not the place
			return Map.of();
		} finally {
			script.getTargets().clear();
			script.getTargets().addAll(declared);
		}
		Set<Integer> refused = code.refusals().stream().map(refusal -> refusal.index()).collect(Collectors.toSet());
		Map<Integer, List<Concealment>> result = new LinkedHashMap<>();
		Concealments.byStatement(code.concealments()).forEach((index, list) -> {
			if (!refused.contains(index)) {
				result.put(index, List.copyOf(list));
			}
		});
		return result;
	}

	/**
	 * Whether any statement writes a search parameter, a group-by or a fusion, a prefetch stage writes a weight or params, or a vector
	 * index is declared (a target may conceal its family, as LanceDB does for hnsw).
	 */
	static boolean writesParameters(Script script) {
		for (Method statement : script.getMethods()) {
			if (grouped(statement) || ModelUtil.written(statement, FUSION)) {
				return true;
			}
			for (EObject object : (Iterable<EObject>) statement::eAllContents) {
				if (hasSetFeature(object) || object instanceof VectorIndex || grouped(object)) {
					return true;
				}
				if (object instanceof Prefetch stage
						&& (ModelUtil.written(stage, "weight") || stage.getParams() != null)) {
					return true;
				}
			}
		}
		return false;
	}

	private static boolean grouped(EObject object) {
		return object instanceof QueryMethod && object.eClass().getEStructuralFeature("groupBy") != null
				&& object.eGet(object.eClass().getEStructuralFeature("groupBy")) != null;
	}

	private static boolean hasSetFeature(EObject object) {
		return object instanceof SearchParams && object.eClass().getEAllStructuralFeatures().stream()
				.anyMatch(feature -> ModelUtil.written(object, feature.getName()));
	}

	/**
	 * The row id ({@code <Statement>.<feature>}) a concealed parameter belongs to: {@code prefetches} for a stage or the
	 * params of a stage, {@code legs} for the params of a hybrid leg, else {@code params}; a concealed vector index
	 * family belongs to the index's own row ({@code Concept VectorIndex}), a limited group-by and another fusion to the
	 * {@code groupBy} and {@code fusion} rows of the search.
	 */
	public static String row(Concealment concealment) {
		if (concealment.host() instanceof VectorIndex index) {
			return ConstructIds.of(index.eClass()); // the index's own row, Concept VectorIndex
		}
		if (concealment.host() instanceof QueryMethod query) {
			return query.eClass().getName() + "." + (FUSION.equals(concealment.parameter()) ? FUSION : GROUP_BY);
		}
		String statement = concealment.statement().eClass().getName();
		for (EObject object = concealment.host(); object != null && object != concealment.statement(); object = object
				.eContainer()) {
			if (object instanceof Prefetch) {
				return statement + ".prefetches";
			}
			if (object instanceof HybridLeg) {
				return statement + ".legs";
			}
		}
		return statement + ".params";
	}

	/**
	 * The entry with the statement's concealed parameters of its row: a native row becomes concealed, and the
	 * parameters with their reasons follow the row's reason. Entries of other rows, absent entries and unsupported rows
	 * are returned as they are.
	 */
	public static CoverageEntry apply(CoverageEntry entry, List<Concealment> concealments) {
		if (entry == null || concealments == null || concealments.isEmpty()
				|| entry.status() == CoverageStatus.UNSUPPORTED) {
			return entry;
		}
		List<String> named = new ArrayList<>();
		for (Concealment concealment : concealments) {
			if (row(concealment).equals(entry.construct()) && !named.contains(concealment.describe())) {
				named.add(concealment.describe());
			}
		}
		if (named.isEmpty()) {
			return entry;
		}
		String added = (entry.construct().endsWith("." + GROUP_BY) ? "limited on "
				: entry.construct().endsWith("." + FUSION) ? "different on " : "not applied on ") + entry.vendor()
				+ " in this statement, reported as concealed: "
				+ String.join("; ", named);
		String reason = entry.reason() == null || entry.reason().isEmpty() ? added : entry.reason() + " | " + added;
		return new CoverageEntry(entry.vendor(), entry.construct(), entry.eClass(), entry.feature(),
				CoverageStatus.CONCEALED, entry.pending(), reason, entry.python(), entry.typescript(), entry.java(),
				entry.reference(), entry.notes());
	}
}
