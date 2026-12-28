package org.ftn.vecDSL.generator.milvus

import java.util.LinkedHashMap
import java.util.List
import java.util.Map
import org.ftn.vecDSL.generator.code.Code
import org.ftn.vecDSL.generator.code.Code.Expr
import org.ftn.vecDSL.generator.common.Py
import org.ftn.vecDSL.generator.common.Unsupported
import org.ftn.vecDSL.util.ModelUtil
import org.ftn.vecDSL.vecDSL.AndCondition
import org.ftn.vecDSL.vecDSL.BoolLit
import org.ftn.vecDSL.vecDSL.Condition
import org.ftn.vecDSL.vecDSL.EComparisonOp
import org.ftn.vecDSL.vecDSL.EGeoUnit
import org.ftn.vecDSL.vecDSL.EScalarDType
import org.ftn.vecDSL.vecDSL.ETextOp
import org.ftn.vecDSL.vecDSL.EUnaryOp
import org.ftn.vecDSL.vecDSL.ElementPredicate
import org.ftn.vecDSL.vecDSL.EnvRef
import org.ftn.vecDSL.vecDSL.Field
import org.ftn.vecDSL.vecDSL.FieldPath
import org.ftn.vecDSL.vecDSL.FilterBlock
import org.ftn.vecDSL.vecDSL.GeoPoint
import org.ftn.vecDSL.vecDSL.GeoPredicate
import org.ftn.vecDSL.vecDSL.ListLit
import org.ftn.vecDSL.vecDSL.Literal
import org.ftn.vecDSL.vecDSL.NotCondition
import org.ftn.vecDSL.vecDSL.NullLit
import org.ftn.vecDSL.vecDSL.NumberLit
import org.ftn.vecDSL.vecDSL.OrCondition
import org.ftn.vecDSL.vecDSL.ParamRef
import org.ftn.vecDSL.vecDSL.PayloadField
import org.ftn.vecDSL.vecDSL.Predicate
import org.ftn.vecDSL.vecDSL.StringLit

/**
 * Builds a Milvus boolean expression from vecDSL conditions. Program parameters and environment values
 * become {name} placeholders that the runtime fills with escaped Milvus literals, so the same expression
 * runs on standalone and embedded deployments.
 *
 * Null follows Definition 7.20 (SEMANTICS.md section 5): on a nullable field, neq and not_in carry an explicit
 * 'or f is null', and a negation is pushed to the leaves (De Morgan) with the same explicit test, so the expression has
 * the rule's meaning whether Milvus evaluates a comparison with null as false or as unknown.
 */
class MilvusFilter {

	/** the check refuses a comparison with null (WF-Null); the generator gives the same message. */
	public static val NULL_LITERAL = 'comparison with null is constant; use is_null or is_not_null'
	static val OPEN = String.valueOf(1 as char)
	static val CLOSE = String.valueOf(2 as char)

	val List<String> conjuncts = newArrayList
	val Map<String, Expr> values = new LinkedHashMap
	/** The array of structs whose elements a MATCH_ANY condition tests, while one is rendered (MAPPING.md note 14). */
	var PayloadField element

	def MilvusFilter where(FilterBlock block) {
		if (block !== null) {
			conjuncts += render(block.condition)
		}
		this
	}

	def MilvusFilter add(String expression) {
		conjuncts += expression
		this
	}

	def boolean isEmpty() {
		conjuncts.empty
	}

	def String placeholder(String name, Expr value) {
		values.put(name, value)
		OPEN + name + CLOSE
	}

	def Code.Filter code() {
		if (conjuncts.empty) {
			return null
		}
		var template = if (conjuncts.size == 1) conjuncts.head else conjuncts.map['(' + it + ')'].join(' and ')
		for (name : values.keySet) {
			template = template.replace(OPEN + name + CLOSE, '{' + name + '}')
		}
		new Code.Filter(template, new LinkedHashMap(values))
	}

	def String render(Condition condition) {
		switch condition {
			OrCondition: render(condition.left) + ' or ' + render(condition.right)
			AndCondition: grouped(condition.left) + ' and ' + grouped(condition.right)
			NotCondition: negated(condition.operand)
			Predicate: predicate(condition)
			GeoPredicate: geo(condition)
			ElementPredicate: any(condition.target, condition.condition)
			default: throw Unsupported.of(condition.eClass.name)
		}
	}

	/**
	 * One element of the array of structs satisfies the whole condition (MAPPING.md note 14):
	 * MATCH_ANY(field, condition) with the sub-fields as $[name]; without a condition the array has an element.
	 */
	def String element(Field field, Condition condition) {
		if (!(field instanceof PayloadField) || !MilvusSchema.structArray(field as PayloadField)) {
			throw Unsupported.of('an element condition on ' + ModelUtil.fieldName(field) + ', which is not an array of structs with sub-fields')
		}
		val name = ModelUtil.fieldName(field)
		if (condition === null) return 'array_length(' + name + ') > 0'
		if (element !== null) throw Unsupported.of('element conditions inside an element condition; Milvus does not nest MATCH_ANY')
		element = field as PayloadField
		try {
			'MATCH_ANY(' + name + ', ' + render(condition) + ')'
		} finally {
			element = null
		}
	}

	def private String any(FieldPath target, Condition condition) {
		if (target.rawPath !== null || !target.subFields.empty) throw Unsupported.of("the 'any' predicate on a nested path")
		element(target.field, condition)
	}

	/**
	 * The Boolean complement of a condition: De Morgan over and and or, a double negation cancels, neq and not_in
	 * become eq and in (false on null), a null test its opposite, and any other test on a nullable field
	 * '(not (test) or f is null)', which is true on null as Definition 7.20 (g) requires.
	 */
	def private String negated(Condition condition) {
		switch condition {
			OrCondition: '(' + negated(condition.left) + ') and (' + negated(condition.right) + ')'
			AndCondition: '(' + negated(condition.left) + ' or ' + negated(condition.right) + ')'
			NotCondition: '(' + render(condition.operand) + ')'
			Predicate: negatedPredicate(condition)
			default: 'not (' + render(condition) + ')'
		}
	}

	def private String negatedPredicate(Predicate predicate) {
		val field = nullableField(predicate)
		if (field === null) return 'not (' + render(predicate) + ')'
		if (predicate.value !== null && predicate.op == EComparisonOp.NEQ) return field + ' == ' + value(predicate.value)
		if (predicate.value !== null && predicate.op == EComparisonOp.NOT_IN) return field + ' in ' + value(predicate.value)
		if (predicate.value === null && predicate.text === null && predicate.lower === null && !ModelUtil.written(predicate, 'lengthOp')) {
			switch predicate.unaryOp {
				case IS_NULL,
				case NOT_EXISTS: return field + ' is not null'
				case IS_NOT_NULL,
				case EXISTS: return field + ' is null'
				default: {}
			}
		}
		'(not (' + render(predicate) + ') or ' + field + ' is null)'
	}

	/** The name of a top-level nullable scalar field a predicate tests, or null (JSON paths, element conditions, non-nullable). */
	def private String nullableField(Predicate predicate) {
		val target = predicate.target
		if (element !== null || target.rawPath !== null || !target.subFields.empty) return null
		val field = target.field
		if (field instanceof PayloadField && (field as PayloadField).nullable && !isJson(field)) ModelUtil.fieldName(field) else null
	}

	def private String grouped(Condition condition) {
		if (condition instanceof OrCondition) '(' + render(condition) + ')' else render(condition)
	}

	def String value(Literal literal) {
		switch literal {
			StringLit: Py.str(literal.value)
			NumberLit: MilvusNumbers.digits(literal)
			BoolLit: if (literal.value) 'true' else 'false'
			ListLit: '[' + literal.items.map[value(it)].join(', ') + ']'
			ParamRef: placeholder(Py.ident(literal.param.name), new Code.Param(literal.param.name))
			EnvRef: placeholder('env_' + Py.ident(literal.variable), new Code.Env(literal.variable))
			NullLit: throw Unsupported.of(NULL_LITERAL)
			default: throw Unsupported.of(literal.eClass.name + ' in filters')
		}
	}

	def static String path(FieldPath path) {
		if (path.rawPath !== null) {
			val segments = path.rawPath.split('\\.')
			return segments.head + segments.tail.map['["' + it + '"]'].join
		}
		val root = ModelUtil.fieldName(path.field)
		if (path.subFields.empty) {
			return root
		}
		if (!isJson(path.field)) {
			throw Unsupported.of('nested paths into ' + root + ', which is not a JSON field')
		}
		root + path.subFields.map['["' + ModelUtil.fieldName(it) + '"]'].join
	}

	def static boolean isJson(Field field) {
		field instanceof PayloadField && #[EScalarDType.JSON, EScalarDType.MAP, EScalarDType.STRUCT].contains((field as PayloadField).type)
	}

	def static boolean isArray(Field field) {
		field instanceof PayloadField && (field as PayloadField).type == EScalarDType.ARRAY
	}

	def private String predicate(Predicate predicate) {
		if (element !== null) return member(predicate)
		val field = path(predicate.target)
		val jsonPath = predicate.target.rawPath !== null || !predicate.target.subFields.empty || isJson(predicate.target.field)
		if (predicate.value !== null) {
			return comparison(field, ModelUtil.leaf(predicate.target), jsonPath, predicate.op, predicate.value)
		}
		if (predicate.text !== null) {
			return text(field, predicate.textOp, predicate.text)
		}
		if (predicate.lower !== null) {
			return field + ' >= ' + value(predicate.lower) + ' and ' + field + ' <= ' + value(predicate.upper)
		}
		if (ModelUtil.written(predicate, 'lengthOp')) {
			return 'ARRAY_LENGTH(' + field + ') ' + operator(predicate.lengthOp) + ' ' + predicate.length
		}
		unary(field, jsonPath, predicate.unaryOp)
	}

	/**
	 * A predicate on a sub-field of the array of structs being tested: $[name] with a comparison, a range or a list
	 * (element-level expressions of MATCH_ANY, planparserv2 Plan.g4 StructSubFieldIdentifier, MAPPING.md note 14).
	 */
	def private String member(Predicate predicate) {
		val target = predicate.target
		if (target.rawPath !== null || !target.subFields.empty || !element.subFields.contains(target.field)) {
			throw Unsupported.of('a predicate on ' + (target.rawPath ?: ModelUtil.fieldName(target.field)) + ' inside the element condition of ' + element.name + '; Milvus element conditions test the sub-fields of the element')
		}
		val field = '$[' + ModelUtil.fieldName(target.field) + ']'
		if (predicate.value !== null) {
			if (predicate.value instanceof NullLit || #[EComparisonOp.CONTAINS, EComparisonOp.CONTAINS_ANY, EComparisonOp.CONTAINS_ALL].contains(predicate.op)) {
				throw Unsupported.of('operator ' + predicate.op.literal + ' inside an element condition')
			}
			return comparison(field, target.field, false, predicate.op, predicate.value)
		}
		if (predicate.lower !== null) {
			return field + ' >= ' + value(predicate.lower) + ' and ' + field + ' <= ' + value(predicate.upper)
		}
		throw Unsupported.of('text, length and null tests inside an element condition; Milvus element conditions compare sub-field values')
	}

	def private String comparison(String field, Field leaf, boolean jsonPath, EComparisonOp op, Literal literal) {
		if (literal instanceof NullLit) throw Unsupported.of(NULL_LITERAL)
		val symbol = operator(op)
		val orNull = if (element === null && !jsonPath && leaf instanceof PayloadField && (leaf as PayloadField).nullable) ' or ' + field + ' is null' else null
		if (op == EComparisonOp.NEQ && orNull !== null) return '(' + field + ' != ' + value(literal) + orNull + ')'
		if (symbol !== null) {
			return field + ' ' + symbol + ' ' + value(literal)
		}
		switch op {
			case IN: field + ' in ' + value(literal)
			case NOT_IN: if (orNull !== null) '(' + field + ' not in ' + value(literal) + orNull + ')' else field + ' not in ' + value(literal)
			case LIKE: field + ' like ' + value(literal)
			case PREFIX: field + ' like ' + Py.str(constant(literal, 'prefix') + '%')
			case CONTAINS:
				if (jsonPath) 'JSON_CONTAINS(' + field + ', ' + value(literal) + ')'
				else if (isArray(leaf)) 'ARRAY_CONTAINS(' + field + ', ' + value(literal) + ')'
				else field + ' like ' + Py.str('%' + constant(literal, 'contains') + '%')
			case CONTAINS_ANY: (if (jsonPath) 'JSON_CONTAINS_ANY(' else 'ARRAY_CONTAINS_ANY(') + field + ', ' + value(literal) + ')'
			case CONTAINS_ALL: (if (jsonPath) 'JSON_CONTAINS_ALL(' else 'ARRAY_CONTAINS_ALL(') + field + ', ' + value(literal) + ')'
			default: throw Unsupported.of('operator ' + op.literal)
		}
	}

	def private String operator(EComparisonOp op) {
		switch op {
			case EQ: '=='
			case NEQ: '!='
			case GT: '>'
			case GTE: '>='
			case LT: '<'
			case LTE: '<='
			default: null
		}
	}

	def private String text(String field, ETextOp op, Literal literal) {
		switch op {
			case MATCH: 'TEXT_MATCH(' + field + ', ' + value(literal) + ')'
			case MATCH_ANY_TERM: 'TEXT_MATCH(' + field + ', ' + value(literal) + ')'
			case CONTAINS_TEXT: 'TEXT_MATCH(' + field + ', ' + value(literal) + ')'
			case MATCH_ALL_TERMS: constant(literal, 'match_all_terms').trim.split('\\s+').map['TEXT_MATCH(' + field + ', ' + Py.str(it) + ')'].join(' and ')
			case PHRASE: 'PHRASE_MATCH(' + field + ', ' + value(literal) + ')'
			case WILDCARD: field + ' like ' + Py.str(constant(literal, 'wildcard').replace('*', '%').replace('?', '_'))
			default: throw Unsupported.of('text operator ' + op.literal)
		}
	}

	def private String unary(String field, boolean jsonPath, EUnaryOp op) {
		switch op {
			case IS_NULL: field + ' is null'
			case IS_NOT_NULL: field + ' is not null'
			case EXISTS: if (jsonPath) 'exists ' + field else field + ' is not null'
			case NOT_EXISTS: if (jsonPath) 'not exists ' + field else field + ' is null'
			case IS_EMPTY: 'ARRAY_LENGTH(' + field + ') == 0'
		}
	}

	def private String geo(GeoPredicate geo) {
		val field = path(geo.target)
		if (geo.center !== null) {
			return 'ST_DWITHIN(' + field + ", '" + point(geo.center) + "', " + Py.num(meters(geo.distance, geo.unit)) + ')'
		}
		if (geo.topLeft !== null) {
			val tl = geo.topLeft
			val br = geo.bottomRight
			return 'ST_WITHIN(' + field + ", '" + polygon(#[tl, corner(tl, br), br, corner(br, tl)]) + "')"
		}
		if (!geo.vertices.empty) {
			return 'ST_WITHIN(' + field + ", '" + polygon(geo.vertices) + "')"
		}
		val wkt = "'" + geo.wkt.replace("'", '') + "'"
		switch geo.relation {
			case INTERSECTS: 'ST_INTERSECTS(' + field + ', ' + wkt + ')'
			case WITHIN: 'ST_WITHIN(' + field + ', ' + wkt + ')'
			case CONTAINS: 'ST_CONTAINS(' + field + ', ' + wkt + ')'
			case DISJOINT: 'not ST_INTERSECTS(' + field + ', ' + wkt + ')'
		}
	}

	def private static String point(GeoPoint point) {
		'POINT(' + Py.num(point.longitude) + ' ' + Py.num(point.latitude) + ')'
	}

	def private static GeoPoint corner(GeoPoint latitudeOf, GeoPoint longitudeOf) {
		val corner = org.ftn.vecDSL.vecDSL.VecDSLFactory.eINSTANCE.createGeoPoint
		corner.latitude = latitudeOf.latitude
		corner.longitude = longitudeOf.longitude
		corner
	}

	def private static String polygon(List<GeoPoint> vertices) {
		val ring = newArrayList
		ring += vertices.map[Py.num(longitude) + ' ' + Py.num(latitude)]
		if (ring.head != ring.last) {
			ring += ring.head
		}
		'POLYGON((' + ring.join(', ') + '))'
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
