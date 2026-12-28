package org.ftn.vecDSL.generator.weaviate

import java.util.List
import org.ftn.vecDSL.generator.code.Code.Entries
import org.ftn.vecDSL.generator.code.Code.Expr
import org.ftn.vecDSL.generator.common.Unsupported
import org.ftn.vecDSL.util.ModelUtil
import org.ftn.vecDSL.vecDSL.AndCondition
import org.ftn.vecDSL.vecDSL.Condition
import org.ftn.vecDSL.vecDSL.EComparisonOp
import org.ftn.vecDSL.vecDSL.EGeoUnit
import org.ftn.vecDSL.vecDSL.EScalarDType
import org.ftn.vecDSL.vecDSL.ElementPredicate
import org.ftn.vecDSL.vecDSL.FieldPath
import org.ftn.vecDSL.vecDSL.FilterBlock
import org.ftn.vecDSL.vecDSL.GeoPredicate
import org.ftn.vecDSL.vecDSL.InvertedIndexSettings
import org.ftn.vecDSL.vecDSL.Literal
import org.ftn.vecDSL.vecDSL.NotCondition
import org.ftn.vecDSL.vecDSL.NullLit
import org.ftn.vecDSL.vecDSL.OrCondition
import org.ftn.vecDSL.vecDSL.PayloadField
import org.ftn.vecDSL.vecDSL.Predicate
import org.ftn.vecDSL.vecDSL.StringLit
import org.ftn.vecDSL.vecDSL.VectorCollection

import static org.ftn.vecDSL.generator.code.Code.*
import static org.ftn.vecDSL.generator.weaviate.WeaviateSchema.kw

/**
 * Builds a Weaviate filter as a data tree that each runtime turns into its SDK's filter objects:
 * {"and": [...]}, {"or": [...]}, {"not": f} and leaves {"path", "op", "value"}. Leaves on number properties
 * carry "number": true so that runtimes send floating-point values. SQL-style 'like' patterns are converted
 * to Weaviate wildcards by the runtime.
 */
class WeaviateFilter {

	static val FULL_TEXT_COMPARED = '; Weaviate compares the word tokens of a full-text field, so the comparison would also hold for values that only share words with the given value. Declare a second field that is not full-text, write the same value to it and compare that field'

	val VectorCollection collection
	val List<Expr> conjuncts = newArrayList

	new(VectorCollection collection) {
		this.collection = collection
	}

	def WeaviateFilter where(FilterBlock block) {
		if (block !== null) conjuncts += render(block.condition)
		this
	}

	def boolean isEmpty() {
		conjuncts.empty
	}

	def Expr code() {
		if (conjuncts.empty) null else if (conjuncts.size == 1) conjuncts.head else kw('and', items(conjuncts))
	}

	def private Expr render(Condition condition) {
		switch condition {
			OrCondition: kw('or', items(#[render(condition.left), render(condition.right)]))
			AndCondition: kw('and', items(#[render(condition.left), render(condition.right)]))
			NotCondition: kw('not', render(condition.operand))
			Predicate: predicate(condition)
			GeoPredicate: geo(condition)
			ElementPredicate: throw Unsupported.of("element predicates ('any')")
			default: throw Unsupported.of(condition.eClass.name)
		}
	}

	def private String path(FieldPath path) {
		if (path.rawPath !== null || !path.subFields.empty) {
			throw Unsupported.of('nested paths; Weaviate filters on nested object properties are a preview feature (PROVISIONAL)')
		}
		WeaviateSchema.propertyName(collection, path.field)
	}

	def private boolean isNumber(FieldPath path) {
		val field = path.field
		field instanceof PayloadField && #[EScalarDType.FLOAT, EScalarDType.DOUBLE].contains(element(field as PayloadField))
	}

	def private boolean isArray(FieldPath path) {
		path.field instanceof PayloadField && (path.field as PayloadField).type == EScalarDType.ARRAY
	}

	def private EScalarDType element(PayloadField field) {
		if (field.type == EScalarDType.ARRAY) field.elementType else field.type
	}

	def private Entries leaf(FieldPath target, String op, Expr value) {
		val result = kw('path', text(path(target)), 'op', text(op))
		if (value !== null) result.put('value', value)
		if (isNumber(target)) result.put('number', flag(true))
		if (value !== null && op != 'is_null' && exactText(target) !== null) result.put('exact', flag(true))
		result
	}

	/** The text field of a path whose property holds one exact token per value (note 30), or null. */
	def private PayloadField exactText(FieldPath target) {
		val field = target.field
		if (field instanceof PayloadField && WeaviateSchema.isText(field as PayloadField)
			&& !WeaviateSchema.isFullText(collection, field as PayloadField)) field as PayloadField else null
	}

	/** Refuses a comparison on a full-text field, whose property holds word tokens (note 30). */
	def private void compared(FieldPath target, String op) {
		val field = target.field
		if (field instanceof PayloadField && WeaviateSchema.isText(field as PayloadField)
			&& WeaviateSchema.isFullText(collection, field as PayloadField)) {
			throw Unsupported.of(op + ' on full-text field ' + ModelUtil.fieldName(field) + FULL_TEXT_COMPARED)
		}
	}

	def private Expr predicate(Predicate predicate) {
		val target = predicate.target
		if (predicate.value !== null) return comparison(target, predicate.op, predicate.value)
		if (predicate.text !== null) return textPredicate(target, predicate)
		if (predicate.lower !== null) {
			compared(target, 'between')
			return kw('and', items(#[leaf(target, 'gte', value(predicate.lower)), leaf(target, 'lte', value(predicate.upper))]))
		}
		if (ModelUtil.written(predicate, 'lengthOp')) return length(target, 'length', predicate.lengthOp, predicate.length)
		switch predicate.unaryOp {
			case IS_NULL,
			case NOT_EXISTS: nullTest(target, predicate, true)
			case IS_NOT_NULL,
			case EXISTS: nullTest(target, predicate, false)
			case IS_EMPTY: length(target, 'is_empty', EComparisonOp.EQ, 0)
		}
	}

	def private Expr comparison(FieldPath target, EComparisonOp op, Literal literal) {
		if (literal instanceof NullLit) throw Unsupported.of('comparison with null is constant; use is_null or is_not_null')
		compared(target, op.literal)
		switch op {
			case EQ: leaf(target, 'eq', value(literal))
			case NEQ: leaf(target, 'neq', value(literal))
			case GT: leaf(target, 'gt', value(literal))
			case GTE: leaf(target, 'gte', value(literal))
			case LT: leaf(target, 'lt', value(literal))
			case LTE: leaf(target, 'lte', value(literal))
			case IN: leaf(target, 'contains_any', value(literal))
			case NOT_IN: leaf(target, 'contains_none', value(literal))
			case LIKE: leaf(target, 'like', value(literal))
			case PREFIX: leaf(target, 'like', text(constant(literal, 'prefix') + '%'))
			case CONTAINS:
				if (isArray(target)) leaf(target, 'contains_any', items(#[value(literal)]))
				else leaf(target, 'like', text('%' + constant(literal, 'contains') + '%'))
			case CONTAINS_ANY: leaf(target, 'contains_any', value(literal))
			case CONTAINS_ALL: leaf(target, 'contains_all', value(literal))
			default: throw Unsupported.of('operator ' + op.literal)
		}
	}

	def private Expr textPredicate(FieldPath target, Predicate predicate) {
		if (exactText(target) !== null) {
			throw Unsupported.of(WeaviateStatements.NOT_FULL_TEXT.replace('%s', predicate.textOp.literal + ' on ' + ModelUtil.fieldName(target.field)))
		}
		switch predicate.textOp {
			case MATCH,
			case MATCH_ANY_TERM,
			case CONTAINS_TEXT: leaf(target, 'any_terms', value(predicate.text))
			case MATCH_ALL_TERMS: leaf(target, 'all_terms', value(predicate.text))
			case WILDCARD: leaf(target, 'wildcard', value(predicate.text))
			default: throw Unsupported.of('text operator ' + predicate.textOp.literal)
		}
	}

	def private Expr nullTest(FieldPath target, Predicate predicate, boolean missing) {
		val result = leaf(target, 'is_null', flag(missing))
		indexed(settings.exists[indexNullState], predicate.unaryOp.literal, target, 'index-null-state', 'null state')
		result
	}

	/** Refuses a condition whose inverted index the collection does not declare; the server would refuse the request. */
	def private void indexed(boolean declared, String condition, FieldPath target, String setting, String index) {
		if (!declared) throw Unsupported.of(condition + ' on ' + ModelUtil.fieldName(target.field) + ' without ' + setting + '; Weaviate answers it from the '
			+ index + ' index, which a collection has only when it is created with it. Declare the collection with extension weaviate { inverted-index ' + setting + ' }')
	}

	def private Iterable<InvertedIndexSettings> settings() {
		collection.extensions.filter[vendor == WeaviateGenerator.VENDOR].map[items].flatten.filter(InvertedIndexSettings)
	}

	def private Expr length(FieldPath target, String condition, EComparisonOp op, int length) {
		if (!#[EComparisonOp.EQ, EComparisonOp.NEQ, EComparisonOp.GT, EComparisonOp.GTE, EComparisonOp.LT, EComparisonOp.LTE].contains(op)) {
			throw Unsupported.of('length operator ' + op.literal)
		}
		val name = text(path(target))
		indexed(settings.exists[indexPropertyLength], condition, target, 'index-property-length', 'property length')
		kw('path', name, 'op', text('length'), 'compare', text(op.literal), 'value', num(length))
	}

	def private Expr geo(GeoPredicate geo) {
		if (geo.center === null) throw Unsupported.of('geo predicates other than radius')
		kw(
			'path', text(path(geo.target)),
			'op', text('geo'),
			'latitude', num(geo.center.latitude),
			'longitude', num(geo.center.longitude),
			'distance', num(meters(geo.distance, geo.unit))
		)
	}

	def private Expr value(Literal literal) {
		if (literal instanceof NullLit) throw Unsupported.of('comparison with null is constant; use is_null or is_not_null')
		WeaviateStatements.literal(literal)
	}

	def private static double meters(double distance, EGeoUnit unit) {
		switch unit {
			case KILOMETERS: distance * 1000
			case MILES: distance * 1609.344
			default: distance
		}
	}

	def private static String constant(Literal literal, String clause) {
		if (literal instanceof StringLit) literal.value else throw Unsupported.of(clause + ' with a non-constant value')
	}
}
