package org.ftn.vecDSL.generator.oracledb

import java.util.List
import org.ftn.vecDSL.generator.code.Code.Expr
import org.ftn.vecDSL.generator.code.Literals
import org.ftn.vecDSL.generator.common.Unsupported
import org.ftn.vecDSL.generator.oracledb.OracledbSql.And
import org.ftn.vecDSL.generator.oracledb.OracledbSql.Cond
import org.ftn.vecDSL.generator.oracledb.OracledbSql.Element
import org.ftn.vecDSL.generator.oracledb.OracledbSql.Not
import org.ftn.vecDSL.generator.oracledb.OracledbSql.Or
import org.ftn.vecDSL.generator.oracledb.OracledbSql.Raw
import org.ftn.vecDSL.generator.oracledb.OracledbSql.Test
import org.ftn.vecDSL.util.ModelUtil
import org.ftn.vecDSL.vecDSL.AndCondition
import org.ftn.vecDSL.vecDSL.Condition
import org.ftn.vecDSL.vecDSL.ElementPredicate
import org.ftn.vecDSL.vecDSL.ElementScope
import org.ftn.vecDSL.vecDSL.EScalarDType
import org.ftn.vecDSL.vecDSL.FieldPath
import org.ftn.vecDSL.vecDSL.FilterBlock
import org.ftn.vecDSL.vecDSL.GeoPredicate
import org.ftn.vecDSL.vecDSL.Literal
import org.ftn.vecDSL.vecDSL.NotCondition
import org.ftn.vecDSL.vecDSL.NullLit
import org.ftn.vecDSL.vecDSL.OrCondition
import org.ftn.vecDSL.vecDSL.PayloadField
import org.ftn.vecDSL.vecDSL.Predicate

/**
 * Translates a vecDSL filter into OracledbSql conditions, which OracledbSql renders as a WHERE clause with bind variables.
 * Fields are columns; a path below a nested or json field reads the JSON value with JSON_VALUE, returning the sub-field's
 * type. A negation matches rows where the negated condition is not true (CASE WHEN ... THEN 1 ELSE 0 END = 0), so rows with a null value match it,
 * as the other vecDSL targets treat records without the field. An element condition (the 'within' clause, the 'any'
 * predicate) tests the elements of a JSON array one at a time: its paths start at the element (MAPPING.md O34).
 */
class OracledbFilter {

	static val PATH_KINDS = #{EScalarDType.INT -> 'number', EScalarDType.BIGINT -> 'number', EScalarDType.INT8 -> 'number',
		EScalarDType.FLOAT -> 'number', EScalarDType.DOUBLE -> 'number', EScalarDType.BOOL -> 'boolean',
		EScalarDType.VARCHAR -> 'string', EScalarDType.TEXT -> 'string', EScalarDType.DATE -> 'date', EScalarDType.DATETIME -> 'timestamp',
		EScalarDType.TIMESTAMPTZ -> 'timestamptz', EScalarDType.UUID -> 'string'}

	val List<Cond> collected = newArrayList
	/** Whether the conditions translated here are those of one element of an array (paths relative to the element). */
	val boolean inElement

	new() {
		this(false)
	}

	new(boolean inElement) {
		this.inElement = inElement
	}

	/**
	 * The 'within' clause of a vector search: the records with an element of the array that satisfies the clause's condition
	 * (MAPPING.md O34). 'collapse' combines element scores, which these elements do not have.
	 */
	def OracledbFilter within(ElementScope scope) {
		if (scope !== null) {
			if (ModelUtil.written(scope, 'collapse') || ModelUtil.written(scope, 'collapseK')) throw Unsupported.of(OracledbStatements.NO_ELEMENT_SCORES)
			collected += element(scope.field, ModelUtil.fieldName(scope.field), #[], scope.condition)
		}
		this
	}

	def OracledbFilter where(FilterBlock block) {
		if (block !== null) collected += condition(block.condition)
		this
	}

	/** A slice condition: tenant, namespace or partitions. */
	def OracledbFilter slice(String column, List<Expr> values) {
		collected += new Raw(column, values)
		this
	}

	def List<Cond> parts() {
		collected
	}

	def boolean isEmpty() {
		collected.empty
	}

	def Cond condition(Condition node) {
		switch node {
			AndCondition: new And(#[condition(node.left), condition(node.right)])
			OrCondition: new Or(#[condition(node.left), condition(node.right)])
			NotCondition: new Not(condition(node.operand))
			Predicate: test(node)
			GeoPredicate: throw Unsupported.of('geo predicates; not generated for Oracle by vecDSL 2.0; leave it out, or run the program on a target that generates it; a later release could map it to SDO_WITHIN_DISTANCE of Oracle Spatial')
			ElementPredicate: element(node.target)
			default: throw Unsupported.of(node.eClass.name)
		}
	}

	/** The 'any' predicate: some element of the array at the path satisfies the condition. */
	def private Cond element(FieldPath path) {
		if (inElement) throw Unsupported.of("element predicates ('any') inside an element condition")
		if (path.rawPath !== null) throw Unsupported.of('raw paths; the generator filters declared fields and their sub-fields')
		element(ModelUtil.leaf(path), ModelUtil.fieldName(path.field), path.subFields.map[ModelUtil.fieldName(it)].toList,
			(path.eContainer as ElementPredicate).condition)
	}

	def private Cond element(org.ftn.vecDSL.vecDSL.Field array, String column, List<String> below, Condition condition) {
		if (!(array instanceof PayloadField) || (array as PayloadField).type != EScalarDType.ARRAY
				|| !#[EScalarDType.STRUCT, EScalarDType.JSON, EScalarDType.MAP].contains((array as PayloadField).elementType)) {
			throw Unsupported.of('elements of ' + ModelUtil.fieldName(array) + ', which is not an array of structs')
		}
		new Element(column, below, if (condition === null) null else new OracledbFilter(true).condition(condition))
	}

	def private Cond test(Predicate p) {
		val path = p.target
		if (path.rawPath !== null) throw Unsupported.of('raw paths; the generator filters declared fields and their sub-fields')
		val column = if (inElement) null else ModelUtil.fieldName(path.field)
		val segments = if (inElement) (#[ModelUtil.fieldName(path.field)] + path.subFields.map[ModelUtil.fieldName(it)]).toList
				else path.subFields.map[ModelUtil.fieldName(it)].toList
		val pathKind = if (segments.empty) null else leafKind(path)
		if (p.text !== null) {
			if (p.textOp.literal == 'fuzzy') throw Unsupported.of('the fuzzy text operator; not generated for Oracle by vecDSL 2.0; leave it out, or run the program on a target that generates it; a later release could map it to the FUZZY operator of Oracle Text')
			return new Test(column, segments, pathKind, p.textOp.literal, operand(p.text), null)
		}
		if (p.lower !== null) {
			return new Test(column, segments, pathKind, 'between', operand(p.lower), operand(p.upper))
		}
		if (ModelUtil.written(p, 'lengthOp')) {
			if (!#['eq', 'neq', 'gt', 'gte', 'lt', 'lte'].contains(p.lengthOp.literal)) throw Unsupported.of('length ' + p.lengthOp.literal + '; length tests compare with a number')
			return new Test(column, segments, pathKind, 'length_' + p.lengthOp.literal, org.ftn.vecDSL.generator.code.Code.num(p.length), null)
		}
		if (p.value === null) return new Test(column, segments, pathKind, p.unaryOp.literal, null, null)
		if (p.value instanceof NullLit) {
			throw Unsupported.of('comparisons with null; write is_null or is_not_null')
		}
		new Test(column, segments, pathKind, p.op.literal, operand(p.value), null)
	}

	/** The kind of a sub-field read with JSON_VALUE: its declared scalar type. */
	def static String leafKind(FieldPath path) {
		val leaf = ModelUtil.leaf(path)
		if (!(leaf instanceof PayloadField)) throw Unsupported.of('a vector field below a nested field')
		val type = PATH_KINDS.get((leaf as PayloadField).type)
		if (type === null) throw Unsupported.of('filters on sub-field ' + ModelUtil.fieldName(leaf) + ' of type ' + (leaf as PayloadField).type.literal)
		type
	}

	def private Expr operand(Literal literal) {
		switch literal {
			org.ftn.vecDSL.vecDSL.SparseLit: throw Unsupported.of('sparse vectors in a filter')
			org.ftn.vecDSL.vecDSL.EnvRef: throw Unsupported.of('environment references in a filter')
			default: Literals.of(literal)
		}
	}
}
