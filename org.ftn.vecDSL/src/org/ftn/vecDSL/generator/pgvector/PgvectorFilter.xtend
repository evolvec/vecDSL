package org.ftn.vecDSL.generator.pgvector

import java.util.List
import org.ftn.vecDSL.generator.code.Code.Expr
import org.ftn.vecDSL.generator.code.Literals
import org.ftn.vecDSL.generator.common.Unsupported
import org.ftn.vecDSL.generator.pgvector.PgvectorSql.And
import org.ftn.vecDSL.generator.pgvector.PgvectorSql.Cond
import org.ftn.vecDSL.generator.pgvector.PgvectorSql.Element
import org.ftn.vecDSL.generator.pgvector.PgvectorSql.Not
import org.ftn.vecDSL.generator.pgvector.PgvectorSql.Or
import org.ftn.vecDSL.generator.pgvector.PgvectorSql.Raw
import org.ftn.vecDSL.generator.pgvector.PgvectorSql.Test
import org.ftn.vecDSL.util.ModelUtil
import org.ftn.vecDSL.vecDSL.AndCondition
import org.ftn.vecDSL.vecDSL.BoolLit
import org.ftn.vecDSL.vecDSL.Condition
import org.ftn.vecDSL.vecDSL.ElementPredicate
import org.ftn.vecDSL.vecDSL.ElementScope
import org.ftn.vecDSL.vecDSL.EParamType
import org.ftn.vecDSL.vecDSL.EScalarDType
import org.ftn.vecDSL.vecDSL.FieldPath
import org.ftn.vecDSL.vecDSL.FilterBlock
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
 * Translates a vecDSL filter into PgvectorSql conditions, which PgvectorSql renders as a WHERE clause with bound
 * parameters. Fields are columns; a path below a nested or json field reads the jsonb value with #>> and casts it to the
 * sub-field's type. A negation matches rows where the negated condition is not true, so rows with a null value match it,
 * as the other vecDSL targets treat records without the field. An element condition (the 'within' clause, the 'any'
 * predicate) tests the elements of a jsonb array one at a time: its paths start at the element (MAPPING.md note 37).
 */
class PgvectorFilter {

	static val PATH_TYPES = #{EScalarDType.INT -> 'integer', EScalarDType.BIGINT -> 'bigint', EScalarDType.INT8 -> 'smallint',
		EScalarDType.FLOAT -> 'real', EScalarDType.DOUBLE -> 'double precision', EScalarDType.BOOL -> 'boolean',
		EScalarDType.VARCHAR -> 'text', EScalarDType.TEXT -> 'text', EScalarDType.DATE -> 'date', EScalarDType.DATETIME -> 'timestamp',
		EScalarDType.TIMESTAMPTZ -> 'timestamptz', EScalarDType.UUID -> 'uuid'}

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
	 * (MAPPING.md note 37). 'collapse' combines element scores, which these elements do not have.
	 */
	def PgvectorFilter within(ElementScope scope) {
		if (scope !== null) {
			if (ModelUtil.written(scope, 'collapse') || ModelUtil.written(scope, 'collapseK')) throw Unsupported.of(PgvectorStatements.NO_ELEMENT_SCORES)
			collected += element(scope.field, ModelUtil.fieldName(scope.field), #[], scope.condition)
		}
		this
	}

	def PgvectorFilter where(FilterBlock block) {
		if (block !== null) collected += condition(block.condition)
		this
	}

	/** A slice condition: tenant, namespace or partitions. */
	def PgvectorFilter slice(String column, List<Expr> values) {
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
			GeoPredicate: throw Unsupported.of('geo predicates; not generated for pgvector by vecDSL 2.0; leave it out, or run the program on a target that generates it; a later release could map it to earthdistance in contrib')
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
		new Element(column, below, if (condition === null) null else new PgvectorFilter(true).condition(condition))
	}

	def private Cond test(Predicate p) {
		val path = p.target
		if (path.rawPath !== null) {
			if (inElement) throw Unsupported.of('a raw path inside an element condition; name the sub-field of the element')
			return raw(p)
		}
		val column = if (inElement) null else ModelUtil.fieldName(path.field)
		val segments = if (inElement) (#[ModelUtil.fieldName(path.field)] + path.subFields.map[ModelUtil.fieldName(it)]).toList
				else path.subFields.map[ModelUtil.fieldName(it)].toList
		val pathType = if (segments.empty) null else leafType(path)
		if (p.text !== null) {
			if (p.textOp.literal == 'fuzzy') throw Unsupported.of('the fuzzy text operator; not generated for pgvector by vecDSL 2.0; leave it out, or run the program on a target that generates it; a later release could map it to pg_trgm in contrib')
			return new Test(column, segments, pathType, p.textOp.literal, operand(p.text), null)
		}
		if (p.lower !== null) {
			return new Test(column, segments, pathType, 'between', operand(p.lower), operand(p.upper))
		}
		if (ModelUtil.written(p, 'lengthOp')) {
			if (!#['eq', 'neq', 'gt', 'gte', 'lt', 'lte'].contains(p.lengthOp.literal)) throw Unsupported.of('length ' + p.lengthOp.literal + '; length tests compare with a number')
			return new Test(column, segments, pathType, 'length_' + p.lengthOp.literal, org.ftn.vecDSL.generator.code.Code.num(p.length), null)
		}
		if (p.value === null) return new Test(column, segments, pathType, p.unaryOp.literal, null, null)
		if (p.value instanceof NullLit) {
			throw Unsupported.of('comparisons with null; write is_null or is_not_null')
		}
		new Test(column, segments, pathType, p.op.literal, operand(p.value), null)
	}

	/** A test on a raw path, typed by the kind of the value it is written with. */
	def private Cond raw(Predicate p) {
		val segments = p.target.rawPath.split('\\.').toList
		if (p.text !== null) return new Test(PgvectorSql.UNDECLARED, segments, rawType(p.text), p.textOp.literal, operand(p.text), null)
		if (p.lower !== null) {
			if (rawType(p.lower) != rawType(p.upper)) throw Unsupported.of('between on the path ' + p.target.rawPath + ' with bounds of two kinds')
			return new Test(PgvectorSql.UNDECLARED, segments, rawType(p.lower), 'between', operand(p.lower), operand(p.upper))
		}
		if (ModelUtil.written(p, 'lengthOp')) throw Unsupported.of('length on the path ' + p.target.rawPath + '; the field has no declared type to read it by. Declare the field')
		if (p.value === null) return new Test(PgvectorSql.UNDECLARED, segments, PgvectorSql.RAW + 'text', p.unaryOp.literal, null, null)
		if (p.value instanceof NullLit) throw Unsupported.of('comparisons with null; write is_null or is_not_null')
		new Test(PgvectorSql.UNDECLARED, segments, rawType(p.value), p.op.literal, operand(p.value), null)
	}

	/** The type a value of a raw path is read by: that of the literal, of the parameter, or of the items of a list. */
	def private static String rawType(Literal literal) {
		PgvectorSql.RAW + switch literal {
			NumberLit: 'numeric'
			BoolLit: 'boolean'
			StringLit: 'text'
			ListLit: {
				val kinds = literal.items.map[rawType(it)].toSet
				if (kinds.size > 1) throw Unsupported.of('a list with values of several kinds on a raw path; write one list per kind')
				if (kinds.empty) 'text' else kinds.head.substring(PgvectorSql.RAW.length)
			}
			ParamRef: switch literal.param.type {
				case EParamType.INT,
				case EParamType.FLOAT: 'numeric'
				case EParamType.BOOL: 'boolean'
				case EParamType.TEXT,
				case EParamType.STRING_LIST: 'text'
				default: throw Unsupported.of('a ' + literal.param.type.literal + ' parameter on a raw path')
			}
			default: throw Unsupported.of('a value of this kind on a raw path')
		}
	}

	/** The SQL type of a sub-field read from jsonb: its declared scalar type. */
	def static String leafType(FieldPath path) {
		val leaf = ModelUtil.leaf(path)
		if (!(leaf instanceof PayloadField)) throw Unsupported.of('a vector field below a nested field')
		val type = PATH_TYPES.get((leaf as PayloadField).type)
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
