package org.ftn.vecDSL.generator.milvus;

import java.math.BigDecimal;
import java.math.BigInteger;

import org.eclipse.emf.ecore.EObject;
import org.eclipse.xtext.EcoreUtil2;
import org.ftn.vecDSL.generator.code.Code;
import org.ftn.vecDSL.generator.code.Code.Expr;
import org.ftn.vecDSL.generator.code.Literals;
import org.ftn.vecDSL.generator.common.Unsupported;
import org.ftn.vecDSL.util.ModelUtil;
import org.ftn.vecDSL.vecDSL.BoostBlock;
import org.ftn.vecDSL.vecDSL.Delete;
import org.ftn.vecDSL.vecDSL.EParamType;
import org.ftn.vecDSL.vecDSL.EQueryInputMode;
import org.ftn.vecDSL.vecDSL.EScalarDType;
import org.ftn.vecDSL.vecDSL.Field;
import org.ftn.vecDSL.vecDSL.GetById;
import org.ftn.vecDSL.vecDSL.ListLit;
import org.ftn.vecDSL.vecDSL.Literal;
import org.ftn.vecDSL.vecDSL.Method;
import org.ftn.vecDSL.vecDSL.NumberLit;
import org.ftn.vecDSL.vecDSL.ParamRef;
import org.ftn.vecDSL.vecDSL.Parameter;
import org.ftn.vecDSL.vecDSL.PayloadField;
import org.ftn.vecDSL.vecDSL.Predicate;
import org.ftn.vecDSL.vecDSL.QueryInput;
import org.ftn.vecDSL.vecDSL.QueryMethod;
import org.ftn.vecDSL.vecDSL.RecommendSearch;
import org.ftn.vecDSL.vecDSL.RecordEntry;
import org.ftn.vecDSL.vecDSL.Update;
import org.ftn.vecDSL.vecDSL.VectorCollection;
import org.ftn.vecDSL.vecDSL.VectorField;

/**
 * Whole numbers beyond 2^53 - 1 on Milvus (MAPPING.md note 11). An INT64 value reaches the server and comes back exactly in
 * every host: as a key, in a bigint field, in an array of bigint, and compared with one of them in a filter. Milvus itself
 * gives the records of an auto-id collection such keys. In any other place a host or the server reads numbers as binary64, so
 * the number is refused there.
 */
final class MilvusNumbers {

	private static final BigInteger SAFE = BigInteger.valueOf((1L << 53) - 1);
	private static final BigInteger LONG_MIN = BigInteger.valueOf(Long.MIN_VALUE);
	private static final BigInteger LONG_MAX = BigInteger.valueOf(Long.MAX_VALUE);

	private MilvusNumbers() {
	}

	/** Refuses a whole number beyond 2^53 - 1 wherever it would be rounded. */
	static void check(Method statement) {
		EcoreUtil2.eAllOfType(statement, NumberLit.class).forEach(MilvusNumbers::check);
		for (ParamRef reference : EcoreUtil2.eAllOfType(statement, ParamRef.class)) {
			check(reference.getParam().getDefaultValue());
		}
		VectorCollection written = statement instanceof QueryMethod ? null : ModelUtil.targetCollection(statement);
		if (written != null) {
			ModelUtil.payloadFields(written).forEach(field -> check(field.getDefaultValue()));
		}
	}

	private static void check(Literal value) {
		if (value != null) {
			EcoreUtil2.eAllOfType(value, NumberLit.class).forEach(MilvusNumbers::check);
		}
	}

	private static void check(NumberLit literal) {
		BigInteger value = wide(literal);
		if (value == null || floating(literal)) {
			return;
		}
		if (value.compareTo(LONG_MIN) < 0 || value.compareTo(LONG_MAX) > 0) {
			throw Unsupported.of("the whole number " + value + ", which does not fit 64 bits; keep such values in a varchar field");
		}
		if (!exact(literal) && !binary64(literal, value)) {
			throw Unsupported.of("the whole number " + value + " in this place, where a 64-bit floating point number would round it; Milvus"
					+ " keeps whole numbers beyond " + SAFE + " exactly as keys, in bigint fields, in arrays of bigint and in filters on them");
		}
	}

	/** A literal as a value of the code model, a whole number with every digit. */
	static Expr of(Literal literal) {
		if (literal instanceof ListLit list) {
			return new Code.Items(list.getItems().stream().map(MilvusNumbers::of).toList());
		}
		if (literal instanceof NumberLit number && !floating(number) && wide(number) instanceof BigInteger value) {
			return new Code.Num(number.getValue(), value.toString());
		}
		return Literals.of(literal);
	}

	/** A number literal as text in a filter expression. */
	static String digits(NumberLit literal) {
		return ((Code.Num) of(literal)).digits();
	}

	/**
	 * The whole number beyond 2^53 - 1 that the literal writes, or null. {@link Literals#exact} gives the digits only where they
	 * differ from the shortest decimal of the nearest double; where they are equal (1152921504606847000) that decimal is the
	 * number as written, while the double itself is another one.
	 */
	private static BigInteger wide(NumberLit literal) {
		double value = literal.getValue();
		if (Math.abs(value) <= SAFE.doubleValue()) {
			return null;
		}
		String digits = Literals.exact(literal);
		if (digits != null) {
			return new BigInteger(digits);
		}
		return Math.rint(value) == value && !Double.isInfinite(value) ? new BigDecimal(Double.toString(value)).toBigInteger() : null;
	}

	/** Whether the number is a floating point value by its declared type: of a float or double field or parameter, or in a vector. */
	private static boolean floating(NumberLit literal) {
		EObject parent = holder(literal);
		boolean listed = literal.eContainer() instanceof ListLit;
		if (parent instanceof Parameter parameter) {
			return parameter.getType() == EParamType.FLOAT || parameter.getType() == EParamType.VECTOR
					|| parameter.getType() == EParamType.MULTI_VECTOR;
		}
		if (listed && (parent instanceof RecommendSearch || parent instanceof QueryInput)) {
			return true;
		}
		Field field = field(parent);
		return field instanceof VectorField || type(field) == EScalarDType.FLOAT || type(field) == EScalarDType.DOUBLE;
	}

	/** Whether the nearest double is the number itself and its shortest decimal has the same digits, so that no host changes it. */
	private static boolean binary64(NumberLit literal, BigInteger value) {
		return Literals.exact(literal) == null && new BigDecimal(literal.getValue()).toBigInteger().equals(value);
	}

	/** Whether every host and the server carry the number as a 64-bit integer. */
	private static boolean exact(NumberLit literal) {
		if (EcoreUtil2.getContainerOfType(literal, BoostBlock.class) != null) {
			return false;
		}
		EObject parent = holder(literal);
		return parent instanceof GetById || parent instanceof Update || parent instanceof Delete || parent instanceof RecommendSearch
				|| parent instanceof QueryInput input && input.getKind() == EQueryInputMode.ID
				|| type(field(parent)) == EScalarDType.INT || type(field(parent)) == EScalarDType.BIGINT;
	}

	private static EObject holder(NumberLit literal) {
		EObject parent = literal.eContainer();
		while (parent instanceof ListLit) {
			parent = parent.eContainer();
		}
		return parent;
	}

	/** The field a value is written to or compared with, or null: a path into a JSON field has none. */
	private static Field field(EObject parent) {
		if (parent instanceof RecordEntry entry) {
			return entry.getField();
		}
		if (parent instanceof Predicate predicate) {
			return predicate.getTarget() == null || predicate.getTarget().getRawPath() != null || !predicate.getTarget().getSubFields().isEmpty()
					? null : predicate.getTarget().getField();
		}
		return parent instanceof PayloadField payload ? payload : null;
	}

	/** The type of a field's values, for an array that of its elements. */
	private static EScalarDType type(Field field) {
		if (!(field instanceof PayloadField payload)) {
			return null;
		}
		return payload.getType() == EScalarDType.ARRAY ? payload.getElementType() : payload.getType();
	}
}
