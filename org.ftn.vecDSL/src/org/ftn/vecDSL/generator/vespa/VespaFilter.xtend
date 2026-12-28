package org.ftn.vecDSL.generator.vespa

import java.util.List
import org.ftn.vecDSL.generator.code.Code.Expr
import org.ftn.vecDSL.generator.code.Literals
import org.ftn.vecDSL.generator.common.Unsupported
import org.ftn.vecDSL.generator.vespa.VespaPackage.Schema
import org.ftn.vecDSL.generator.vespa.VespaQueries.And
import org.ftn.vecDSL.generator.vespa.VespaQueries.Cond
import org.ftn.vecDSL.generator.vespa.VespaQueries.Not
import org.ftn.vecDSL.generator.vespa.VespaQueries.Or
import org.ftn.vecDSL.generator.vespa.VespaQueries.Same
import org.ftn.vecDSL.generator.vespa.VespaQueries.Test
import org.ftn.vecDSL.util.ModelUtil
import org.ftn.vecDSL.vecDSL.AndCondition
import org.ftn.vecDSL.vecDSL.Condition
import org.ftn.vecDSL.vecDSL.ElementPredicate
import org.ftn.vecDSL.vecDSL.EnvRef
import org.ftn.vecDSL.vecDSL.Field
import org.ftn.vecDSL.vecDSL.FieldPath
import org.ftn.vecDSL.vecDSL.FilterBlock
import org.ftn.vecDSL.vecDSL.GeoPredicate
import org.ftn.vecDSL.vecDSL.Literal
import org.ftn.vecDSL.vecDSL.NotCondition
import org.ftn.vecDSL.vecDSL.NullLit
import org.ftn.vecDSL.vecDSL.OrCondition
import org.ftn.vecDSL.vecDSL.Predicate
import org.ftn.vecDSL.vecDSL.SparseLit
import org.ftn.vecDSL.vecDSL.StringLit
import org.ftn.vecDSL.vecDSL.VectorCollection

import static org.ftn.vecDSL.generator.code.Code.*

/**
 * Translates a vecDSL filter into VespaQueries conditions on the fields of the collection's schema. Every value becomes an @parameter
 * of the YQL. A negation matches the documents where the negated condition does not hold, so documents without the field match it,
 * as on the other vecDSL targets.
 */
class VespaFilter {

	/** Why full-text fields have no fuzzy match in YQL. */
	public static val NO_FUZZY = 'the fuzzy operator matches string attributes (single, array or weighted set), not the terms of an index field, so full-text fields have no fuzzy match'

	/** Why a 'within' clause needs a condition (MAPPING.md note 45). */
	public static val NO_ELEMENT_TEST = "a 'within' clause without a condition; YQL has no test for a non-empty array (sameElement matches conditions on the members, and a missing value has no test, as is_null). Write a condition on a member"

	val VespaSchema schema
	val VectorCollection collection
	val Schema current
	val List<Cond> collected = newArrayList
	/** The array of structs whose elements a sameElement condition tests, while one is rendered (MAPPING.md note 45). */
	var VespaPackage.Field element
	var Field declaredElement

	new(VespaSchema schema, VectorCollection collection) {
		this.schema = schema
		this.collection = collection
		this.current = schema.schema(collection)
	}

	def VespaFilter where(FilterBlock block) {
		if (block !== null) collected += condition(block.condition)
		this
	}

	/** A slice condition: the hidden attribute (tenant, namespace or partition) equals one of the values. */
	def VespaFilter slice(String attribute, List<Expr> values) {
		if (!current.has(attribute)) throw Unsupported.of('a slice of collection ' + collection.name + ', which declares no ' + attribute.substring(7))
		collected += if (values.size == 1) new Test(attribute, 'STRING', 'eq', values.head, null) else new Test(attribute, 'STRING', 'in', items(values), null)
		this
	}

	def VespaFilter add(Cond extra) {
		collected += extra
		this
	}

	def List<Cond> parts() {
		collected
	}

	def Cond condition(Condition node) {
		switch node {
			AndCondition: new And(#[condition(node.left), condition(node.right)])
			OrCondition: new Or(#[condition(node.left), condition(node.right)])
			NotCondition: new Not(condition(node.operand))
			Predicate: test(node)
			GeoPredicate: throw Unsupported.of('geo predicates; Vespa would carry them as position fields and the geoLocation operator, which the generated programs do not write. Filter on numeric latitude and longitude fields with ranges')
			ElementPredicate: {
				if (node.target.rawPath !== null || !node.target.subFields.empty) throw Unsupported.of("the 'any' predicate on a nested path")
				element(node.target.field, node.condition)
			}
			default: throw Unsupported.of(node.eClass.name)
		}
	}

	/**
	 * One element of the array of structs satisfies the whole condition (MAPPING.md note 45): F contains
	 * sameElement(condition on the members), a filter, so a search keeps its score.
	 */
	def Cond element(Field declared, Condition condition) {
		val named = schema.name(collection, declared)
		if (!current.has(named) || !current.field(named).structs) {
			throw Unsupported.of('an element condition on ' + named + ', which is not an array of structs with sub-fields')
		}
		if (condition === null) throw Unsupported.of(NO_ELEMENT_TEST)
		if (element !== null) throw Unsupported.of('an element condition inside an element condition; sameElement does not nest')
		element = current.field(named)
		declaredElement = declared
		try {
			new Same(named, condition(condition))
		} finally {
			element = null
			declaredElement = null
		}
	}

	def private Cond test(Predicate p) {
		val target = field(p.target)
		if (p.text !== null) return textTest(target, p)
		if (p.lower !== null) return new Test(target.name, target.kind, 'between', operand(p.lower), operand(p.upper))
		if (ModelUtil.written(p, 'lengthOp')) throw Unsupported.of('length predicates; YQL has no operator on the number of values of a field')
		if (p.value === null) {
			throw Unsupported.of('the ' + p.unaryOp.literal + ' test; YQL has no test for a missing value (YqlParser converts no IS_NULL or IS_NOT_NULL node)')
		}
		if (p.value instanceof NullLit) throw Unsupported.of('comparisons with null; write is_null or is_not_null')
		val op = p.op.literal
		switch op {
			case 'like': like(target, p.value)
			case 'contains',
			case 'contains_any',
			case 'contains_all': {
				if (!target.array()) throw Unsupported.of(op + ' on ' + target.name + ', which is not an array field')
				new Test(exact(target).name, exact(target).kind, op, operand(p.value), null)
			}
			default: new Test(exact(target).name, exact(target).kind, op, operand(p.value), null)
		}
	}

	/** Text operators on full-text fields: all terms, any term or a phrase of the user text, which is never parsed as query syntax. */
	def private Cond textTest(VespaPackage.Field target, Predicate p) {
		if (!target.text()) throw Unsupported.of('the ' + p.textOp.literal + ' text operator on ' + target.name + ', which is not a full-text field')
		val op = switch p.textOp.literal {
			case 'match',
			case 'match_all_terms': 'text_all'
			case 'match_any_term': 'text_any'
			case 'phrase': 'text_phrase'
			case 'regex': throw Unsupported.of('the regex text operator; YQL matches regular expressions on attributes only, and case-insensitively (the matches operator)')
			case 'fuzzy': throw Unsupported.of('the fuzzy text operator; ' + NO_FUZZY)
			default: throw Unsupported.of('the ' + p.textOp.literal + ' text operator; Vespa would carry it with the prefix and substring term annotations, which the generated programs do not write. Use the text operators match or phrase, or a prefix pattern (like "abc%") on a string field')
		}
		new Test(target.name, target.kind, op, operand(p.text), null)
	}

	/**
	 * like on the exact attribute: a prefix match for a pattern whose only wildcard is one trailing %, else a regular expression over
	 * the whole value (MAPPING.md note 52), in which % is any run of characters and _ one character.
	 */
	def private Cond like(VespaPackage.Field target, Literal value) {
		if (!(value instanceof StringLit)) throw Unsupported.of('like with a pattern from a parameter; the generator reads the pattern at generation time')
		val pattern = (value as StringLit).value
		val stem = if (pattern.empty) '' else pattern.substring(0, pattern.length - 1)
		if (!pattern.endsWith('%') || stem.contains('%') || stem.contains('_')) {
			if (element !== null) throw Unsupported.of('the like pattern ' + pattern + ' inside an element condition; sameElement tests words and prefixes of a member. Write a prefix pattern ("abc%")')
			if (exact(target).kind != 'STRING') throw Unsupported.of('like on ' + target.name + ', which is not a string field')
			return new Test(exact(target).name, 'STRING', 'matches', text(regex(pattern)), null)
		}
		new Test(exact(target).name, exact(target).kind, 'prefix', text(stem), null)
	}

	/** A like pattern as a regular expression that RE2 and java.util.regex read alike; every other ASCII sign is escaped. */
	def static String regex(String pattern) {
		val result = new StringBuilder('(?s)^')
		for (character : pattern.toCharArray) {
			val sign = String.valueOf(character)
			if (sign == '%') result.append('.*')
			else if (sign == '_') result.append('.')
			else if (character.compareTo(Character.valueOf('\u0080')) < 0 && !Character.isLetterOrDigit(character) && !Character.isWhitespace(character)) result.append('\\').append(sign)
			else result.append(sign)
		}
		result.append('$').toString
	}

	/** The exact attribute of a field: the field itself, or the vecdsl_exact_ companion of a full-text field. */
	def private VespaPackage.Field exact(VespaPackage.Field target) {
		if (target.text()) current.field(VespaPackage.EXACT + target.name) else target
	}

	/** The schema field of a path: a declared field, as named after earlier renames. */
	def VespaPackage.Field field(FieldPath path) {
		if (path.rawPath !== null) throw Unsupported.of('raw paths; the generator filters declared fields')
		if (element !== null) {
			if (!path.subFields.empty || path.field.eContainer !== declaredElement) {
				throw Unsupported.of('a condition on ' + ModelUtil.fieldName(path.field) + ' inside the element condition on ' + element.name
					+ ', which is not one of its members; sameElement tests the members of one element')
			}
			return element.member(ModelUtil.fieldName(path.field))
		}
		if (!path.subFields.empty) throw Unsupported.of('sub-field paths; Vespa would carry them as struct-field attributes of a struct field, which the generated programs do not write. Declare the members as top-level fields, or as an array of structs, whose members within and any test')
		val named = schema.name(collection, path.field)
		if (!current.has(named)) throw Unsupported.of('field ' + named + ', which collection ' + collection.name + ' does not have at this statement')
		current.field(named)
	}

	def private Expr operand(Literal literal) {
		switch literal {
			SparseLit: throw Unsupported.of('sparse vectors in a filter')
			EnvRef: throw Unsupported.of('environment references in a filter')
			default: Literals.of(literal)
		}
	}
}
