package org.ftn.vecDSL.generator.common;

import java.math.BigInteger;
import java.util.ArrayList;
import java.util.LinkedHashMap;
import java.util.LinkedHashSet;
import java.util.List;
import java.util.Map;
import java.util.Set;

import org.eclipse.emf.ecore.EObject;
import org.eclipse.emf.ecore.EStructuralFeature;
import org.eclipse.xtext.EcoreUtil2;
import org.ftn.vecDSL.generator.code.Literals;
import org.ftn.vecDSL.util.ModelUtil;
import org.ftn.vecDSL.vecDSL.Field;
import org.ftn.vecDSL.vecDSL.FieldPath;
import org.ftn.vecDSL.vecDSL.GetById;
import org.ftn.vecDSL.vecDSL.Literal;
import org.ftn.vecDSL.vecDSL.Method;
import org.ftn.vecDSL.vecDSL.NumberLit;
import org.ftn.vecDSL.vecDSL.OutputSpec;
import org.ftn.vecDSL.vecDSL.ParamRef;
import org.ftn.vecDSL.vecDSL.QueryMethod;
import org.ftn.vecDSL.vecDSL.Sample;
import org.ftn.vecDSL.vecDSL.Scroll;
import org.ftn.vecDSL.vecDSL.VectorCollection;

/**
 * What a target refuses in every statement before it maps it, because the program would run and return wrong values
 * without a message:
 * <ul>
 * <li>a field whose name the result already uses. A generated program returns a record as one flat object, in which the
 * similarity is {@code score}, the key may be {@code id}, and a highlight and an explanation have names of their own;</li>
 * <li>a whole number beyond 2^53 - 1 on a target where a host language or the engine reads numbers as binary64;</li>
 * <li>a write into an {@code auto-id} collection that brings a key or needs one ({@link AutoKey}).</li>
 * </ul>
 *
 * @param key where the records of the target carry the primary key
 * @param wideNumbers whether every host carries a whole number of 64 bits to the engine and back
 * @param columns names the generated query gives to columns of its own
 */
public record Admission(Key key, boolean wideNumbers, List<String> columns) {

	/** The name of the primary key in a returned record. */
	public enum Key {
		/** The name of the key field, in every record. */
		FIELD,
		/** {@code id} in the hits of a search, the name of the key field in records read by key, scroll or sample. */
		ID_IN_HITS,
		/** {@code id} in every record. */
		ID
	}

	private static final String ID = "id";
	private static final BigInteger LONG_MIN = BigInteger.valueOf(Long.MIN_VALUE);
	private static final BigInteger LONG_MAX = BigInteger.valueOf(Long.MAX_VALUE);

	public Admission(Key key, boolean wideNumbers) {
		this(key, wideNumbers, List.of());
	}

	public void check(Method statement) {
		AutoKey.check(statement);
		for (QueryMethod query : EcoreUtil2.eAllOfType(statement, QueryMethod.class)) {
			if (feature(query, "output") instanceof OutputSpec output
					&& feature(query, "collection") instanceof VectorCollection collection) {
				names(query, collection, output);
			}
		}
		for (NumberLit literal : EcoreUtil2.eAllOfType(statement, NumberLit.class)) {
			number(literal);
		}
		for (ParamRef reference : EcoreUtil2.eAllOfType(statement, ParamRef.class)) {
			numbers(reference.getParam().getDefaultValue());
		}
		VectorCollection written = statement instanceof QueryMethod ? null : ModelUtil.targetCollection(statement);
		if (written != null) {
			ModelUtil.payloadFields(written).forEach(field -> numbers(field.getDefaultValue()));
		}
	}

	private void names(QueryMethod query, VectorCollection collection, OutputSpec output) {
		boolean scored = !(query instanceof GetById || query instanceof Scroll || query instanceof Sample);
		String keyField = collection.getPrimaryKey() == null ? ID : ModelUtil.fieldName(collection.getPrimaryKey());
		Map<String, String> taken = new LinkedHashMap<>();
		if (key == Key.ID || key == Key.ID_IN_HITS && scored) {
			taken.put(ID, "the primary key");
		}
		if (scored) {
			taken.put("score", "the similarity");
			boolean shaped = shaped(query);
			if (shaped || Boolean.TRUE.equals(feature(query, "explain"))) {
				taken.put("explanation", "the explanation of the score");
			}
			if (shaped || !list(query, "highlighted").isEmpty()) {
				taken.put("highlight", "the highlighted fragments");
				taken.put("highlights", "the highlighted fragments");
			}
			columns.forEach(column -> taken.put(column, "a value of the generated query"));
		}
		Set<String> used = used(query, collection, output);
		used.remove(keyField);
		if (scored && !ID.equals(keyField)) {
			used.add(keyField);
		}
		for (String name : used) {
			if (taken.containsKey(name)) {
				throw Unsupported.of("field " + name + " in the result, sort, grouping, boost or aggregation of this query, whose records hold "
						+ taken.get(name) + " under that name; leave the field out of these clauses"
						+ (scored && !ID.equals(name) && !name.equals(keyField) ? " and read it with get or scroll" : "") + ", or rename it");
			}
		}
		if (used.contains("group") && used.contains("hits")) {
			throw Unsupported.of("fields group and hits together in one result, whose groups have these two names; leave one of them out, or rename it");
		}
	}

	/** The fields the records of a query carry: the output, the stored vectors and what the result clauses read. */
	private static Set<String> used(QueryMethod query, VectorCollection collection, OutputSpec output) {
		Set<String> result = new LinkedHashSet<>();
		List<Field> fields = output.isAllFields() ? collection.getFields() : output.getFields();
		fields.forEach(field -> result.add(ModelUtil.fieldName(field)));
		if (Boolean.TRUE.equals(feature(query, "withVectors"))) {
			ModelUtil.vectorFields(collection).forEach(field -> result.add(ModelUtil.fieldName(field)));
		}
		list(query, "excluded").forEach(field -> result.remove(ModelUtil.fieldName((Field) field)));
		List<EObject> clauses = new ArrayList<>();
		for (String name : List.of("groupBy", "boost")) {
			if (feature(query, name) instanceof EObject clause) {
				clauses.add(clause);
			}
		}
		for (String name : List.of("sortClauses", "aggregations")) {
			list(query, name).forEach(clause -> clauses.add((EObject) clause));
		}
		for (EObject clause : clauses) {
			for (FieldPath path : EcoreUtil2.eAllOfType(clause, FieldPath.class)) {
				result.add(path.getRawPath() != null ? path.getRawPath().split("\\.", -1)[0] : ModelUtil.fieldName(path.getField()));
			}
		}
		return result;
	}

	/** Whether the result clauses go beyond the page of hits, so that a runtime may compute them over a candidate window. */
	private static boolean shaped(QueryMethod query) {
		return feature(query, "cursor") != null || feature(query, "groupBy") != null || feature(query, "mmr") != null
				|| feature(query, "boost") != null || Boolean.TRUE.equals(feature(query, "withTotal"))
				|| !list(query, "sortClauses").isEmpty() || !list(query, "aggregations").isEmpty();
	}

	private void numbers(Literal value) {
		if (value != null) {
			EcoreUtil2.eAllOfType(value, NumberLit.class).forEach(this::number);
		}
	}

	private void number(NumberLit literal) {
		String digits = Literals.exact(literal);
		if (digits == null) {
			return;
		}
		BigInteger value = new BigInteger(digits);
		if (value.compareTo(LONG_MIN) < 0 || value.compareTo(LONG_MAX) > 0) {
			throw Unsupported.of("the whole number " + digits + ", which does not fit 64 bits; keep such values in a varchar field");
		}
		if (!wideNumbers) {
			throw Unsupported.of("the whole number " + digits + ", which a 64-bit floating point number on the way to the engine would round"
					+ "; keep numbers beyond 9007199254740991 in a varchar field");
		}
	}

	private static Object feature(EObject object, String name) {
		EStructuralFeature feature = object.eClass().getEStructuralFeature(name);
		return feature == null ? null : object.eGet(feature);
	}

	private static List<?> list(EObject object, String name) {
		return feature(object, name) instanceof List<?> items ? items : List.of();
	}
}
