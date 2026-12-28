package org.ftn.vecDSL.generator.code;

import java.math.BigDecimal;
import java.util.LinkedHashMap;
import java.util.Map;

import org.eclipse.emf.ecore.EObject;
import org.ftn.vecDSL.generator.code.Code.Expr;
import org.ftn.vecDSL.ir.IrSource;
import org.ftn.vecDSL.ir.Json;
import org.ftn.vecDSL.vecDSL.BoolLit;
import org.ftn.vecDSL.vecDSL.BoostFunction;
import org.ftn.vecDSL.vecDSL.EParamType;
import org.ftn.vecDSL.vecDSL.EScalarDType;
import org.ftn.vecDSL.vecDSL.EnvRef;
import org.ftn.vecDSL.vecDSL.Field;
import org.ftn.vecDSL.vecDSL.FieldPath;
import org.ftn.vecDSL.vecDSL.ListLit;
import org.ftn.vecDSL.vecDSL.Literal;
import org.ftn.vecDSL.vecDSL.NullLit;
import org.ftn.vecDSL.vecDSL.NumberLit;
import org.ftn.vecDSL.vecDSL.Parameter;
import org.ftn.vecDSL.vecDSL.ParamRef;
import org.ftn.vecDSL.vecDSL.PayloadField;
import org.ftn.vecDSL.vecDSL.Predicate;
import org.ftn.vecDSL.vecDSL.QueryInput;
import org.ftn.vecDSL.vecDSL.RecommendSearch;
import org.ftn.vecDSL.vecDSL.RecordEntry;
import org.ftn.vecDSL.vecDSL.SparseLit;
import org.ftn.vecDSL.vecDSL.StringLit;
import org.ftn.vecDSL.vecDSL.VecDSLPackage;
import org.ftn.vecDSL.vecDSL.VectorField;

/**
 * vecDSL literals as code-model values. Every generator renders a number literal through {@link #number(NumberLit)}
 * (an architecture test forbids reading NumberLit.getValue() for rendering elsewhere).
 */
public final class Literals {

	private Literals() {
	}

	public static Expr of(Literal literal) {
		if (literal instanceof StringLit s) {
			return new Code.Text(s.getValue());
		}
		if (literal instanceof NumberLit n) {
			return new Code.Num(number(n), exact(n));
		}
		if (literal instanceof BoolLit b) {
			return new Code.Flag(b.isValue());
		}
		if (literal instanceof NullLit) {
			return new Code.Nil();
		}
		if (literal instanceof ListLit l) {
			return new Code.Items(l.getItems().stream().map(Literals::of).toList());
		}
		if (literal instanceof SparseLit s) {
			Map<Long, Double> weights = new LinkedHashMap<>();
			s.getEntries().forEach(e -> weights.put((long) e.getIndex(), e.getWeight()));
			return new Code.Sparse(weights);
		}
		if (literal instanceof ParamRef p) {
			return new Code.Param(p.getParam().getName());
		}
		if (literal instanceof EnvRef e) {
			return new Code.Env(e.getVariable());
		}
		throw new IllegalArgumentException("unknown literal " + literal);
	}

	/**
	 * The value of a number literal as the target receives it: a number written to a {@code float}
	 * field, compared with one (comparison, between, in and not_in, decay origin) or the default of a {@code float}
	 * field or parameter is the nearest binary32 value, widened to a double. The printers write that double as its
	 * shortest round-trip decimal, so an engine that compares in binary32 and one that compares in binary64 answer
	 * alike. Any other number (a double field, a vector component, a weight, a setting) is unchanged.
	 * The IR keeps the literal as written (N14).
	 */
	public static double number(NumberLit literal) {
		double value = literal.getValue();
		return binary32(literal) ? (double) (float) value : value;
	}

	/** A number literal as text, exact when it is whole. */
	public static String digits(NumberLit literal) {
		return new Code.Num(number(literal), exact(literal)).digits();
	}

	/**
	 * The digits of a whole number that a double would round (beyond 2^53), or null. A number written to or compared with a
	 * float or double field, or a vector component, is a floating-point value: null as well. The shortest decimal of a double
	 * may be the number as written and still differ from the value of the double (1152921504606847000 from 2^60).
	 */
	public static String exact(NumberLit literal) {
		double nearest = literal.getValue();
		String written = IrSource.literal(literal, VecDSLPackage.eINSTANCE.getNumberLit_Value(), nearest);
		if (written == null && Syntax.whole(nearest) && new BigDecimal(nearest).compareTo(new BigDecimal(Json.number(nearest))) != 0) {
			written = Json.number(nearest);
		}
		if (written == null || floating(literal)) {
			return null;
		}
		BigDecimal value = new BigDecimal(written);
		return value.stripTrailingZeros().scale() > 0 ? null : value.toBigInteger().toString();
	}

	private static boolean floating(NumberLit literal) {
		EObject node = literal;
		boolean listed = false;
		while (node.eContainer() instanceof ListLit) {
			listed = true;
			node = node.eContainer();
		}
		EObject parent = node.eContainer();
		if (parent instanceof Parameter parameter) {
			return listed || parameter.getType() == EParamType.FLOAT;
		}
		Field field = parent instanceof RecordEntry entry ? entry.getField()
				: parent instanceof Predicate predicate ? field(predicate.getTarget())
				: parent instanceof PayloadField payload ? payload
				: parent instanceof BoostFunction boost ? field(boost.getTarget()) : null;
		if (field instanceof PayloadField payload) {
			EScalarDType type = payload.getType() == EScalarDType.ARRAY ? payload.getElementType() : payload.getType();
			return type == EScalarDType.FLOAT || type == EScalarDType.DOUBLE;
		}
		return field instanceof VectorField || listed && (parent instanceof QueryInput || parent instanceof RecommendSearch);
	}

	/** Whether a number literal is written to or compared with a float field, or defaults a float field or parameter. */
	public static boolean binary32(Literal literal) {
		EObject node = literal;
		EObject parent = node.eContainer();
		boolean listed = false;
		while (parent instanceof ListLit) {
			listed = true;
			node = parent;
			parent = parent.eContainer();
		}
		if (parent instanceof Predicate predicate) {
			return node != predicate.getText() && isFloat(field(predicate.getTarget()), listed);
		}
		if (parent instanceof RecordEntry entry) {
			return isFloat(entry.getField(), listed);
		}
		if (parent instanceof PayloadField field) {
			return node == field.getDefaultValue() && isFloat(field, listed);
		}
		if (parent instanceof Parameter parameter) {
			return !listed && node == parameter.getDefaultValue() && parameter.getType() == EParamType.FLOAT;
		}
		if (parent instanceof BoostFunction boost) {
			return !listed && node == boost.getOrigin() && isFloat(field(boost.getTarget()), false);
		}
		return false;
	}

	private static Field field(FieldPath path) {
		if (path == null || path.getRawPath() != null) {
			return null;
		}
		return path.getSubFields().isEmpty() ? path.getField() : path.getSubFields().get(path.getSubFields().size() - 1);
	}

	/** A float field, or (for a list value) a float field tested with in or not_in, or an array of floats. */
	private static boolean isFloat(Field field, boolean listed) {
		if (!(field instanceof PayloadField payload)) {
			return false;
		}
		return payload.getType() == EScalarDType.FLOAT
				|| listed && payload.getType() == EScalarDType.ARRAY && payload.getElementType() == EScalarDType.FLOAT;
	}
}
