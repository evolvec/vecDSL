package org.ftn.vecDSL.generator.common;

import org.ftn.vecDSL.generator.code.Code;
import org.ftn.vecDSL.generator.code.Code.Entries;
import org.ftn.vecDSL.util.ModelUtil;
import org.ftn.vecDSL.vecDSL.EFieldLimit;
import org.ftn.vecDSL.vecDSL.EScalarDType;
import org.ftn.vecDSL.vecDSL.EVectorDType;
import org.ftn.vecDSL.vecDSL.Field;
import org.ftn.vecDSL.vecDSL.FieldLimit;
import org.ftn.vecDSL.vecDSL.PayloadField;
import org.ftn.vecDSL.vecDSL.VectorCollection;
import org.ftn.vecDSL.vecDSL.VectorField;

/**
 * The declared field limits a runtime checks before each write (the rules of Qdrant's
 * {@code QdrantSchema.limits}, MAPPING.md note 22, the model of every runtime check).
 * <ul>
 * <li>{@code max_length}: the field's {@code max-length}, in characters;</li>
 * <li>{@code max_items}: the smallest {@code array_len} clause of an array field;</li>
 * <li>{@code max_size}: the smallest {@code max_size} clause of a varchar or text field, in UTF-8 bytes of the value
 * (SEMANTICS.md section 6).</li>
 * </ul>
 * Every other declared limit is either enforced by the declared vector dimension ({@code vector_dim} equal to it) or
 * refused before execution with a message that names the reason, so no declared limit is dropped: array_len on a
 * non-array, max_size on another type, vector_dim on a payload field or different from the dimension, any other limit
 * on a vector field, and limits of sub-fields. The messages are Qdrant's, word for word, so a program gets the same
 * refusal on every target that checks limits in the runtime.
 */
public final class FieldLimits {

	/** The refusal of a limit declared on a field that an alter statement adds. */
	public static final String ADDED_FIELD = "field limits on a field added by alter; the runtime checks the limits declared with the collection before each write";

	private FieldLimits() {
	}

	/**
	 * The limits of the collection's top-level payload fields by field name, for the runtime's write layout, and the
	 * check of the vector fields' limits. {@code fixes} names what fixes a vector's dimension on the target (Qdrant: "the
	 * vector size"), for the message of a vector_dim that differs from it.
	 */
	public static Entries of(VectorCollection c, String fixes) {
		Entries result = Code.entries();
		for (PayloadField field : ModelUtil.payloadFields(c)) {
			Entries limit = payload(field);
			if (!limit.entries().isEmpty()) {
				result.put(ModelUtil.fieldName(field), limit);
			}
		}
		for (VectorField field : ModelUtil.vectorFields(c)) {
			vector(field, fixes);
		}
		return result;
	}

	/** The limits of one payload field (empty when it declares none); refuses a limit the runtime cannot check. */
	public static Entries payload(PayloadField field) {
		String name = ModelUtil.fieldName(field);
		Entries limit = Code.entries();
		if (ModelUtil.written(field, "maxLength")) {
			limit.put("max_length", Code.num(field.getMaxLength()));
		}
		Integer items = null;
		Integer size = null;
		for (FieldLimit clause : field.getLimits()) {
			if (clause.getType() == EFieldLimit.ARRAY_LEN) {
				if (field.getType() != EScalarDType.ARRAY) {
					throw Unsupported.of("array_len on " + name + ", which is not an array");
				}
				items = items == null ? clause.getValue() : Math.min(items, clause.getValue());
			} else if (clause.getType() == EFieldLimit.MAX_SIZE) {
				if (field.getType() != EScalarDType.VARCHAR && field.getType() != EScalarDType.TEXT) {
					throw Unsupported.of("max_size on " + field.getType().getLiteral() + " field " + name
							+ "; the runtime measures the UTF-8 bytes of text values (varchar, text) only");
				}
				size = size == null ? clause.getValue() : Math.min(size, clause.getValue());
			} else {
				throw Unsupported.of("vector_dim on payload field " + name);
			}
		}
		if (items != null) {
			limit.put("max_items", Code.num(items.doubleValue()));
		}
		if (size != null) {
			limit.put("max_size", Code.num(size.doubleValue()));
		}
		subFields(field);
		return limit;
	}

	/** The limits of a vector field: vector_dim equal to the declared dimension, which {@code fixes}; nothing else. */
	public static void vector(VectorField field, String fixes) {
		String name = ModelUtil.fieldName(field);
		for (FieldLimit clause : field.getLimits()) {
			if (clause.getType() != EFieldLimit.VECTOR_DIM) {
				throw Unsupported.of(clause.getType().getLiteral() + " on vector field " + name);
			}
			if (field.getType() == EVectorDType.SPARSE_FLOAT_VECTOR) {
				throw Unsupported.of("vector_dim on sparse field " + name + "; a sparse vector has no dimension");
			}
			if (clause.getValue() != field.getDimension()) {
				throw Unsupported.of("vector_dim " + clause.getValue() + " on vector field " + name + " of dim "
						+ field.getDimension() + "; " + fixes + " fixes the dimension, so a vector_dim limit must equal it");
			}
		}
	}

	/**
	 * A vector_dim limit on a target whose column type ({@code fixes}) already gives every stored vector the declared dimension:
	 * nothing is left to check when the limit is not below it, and no record could be written when it is.
	 */
	public static void fixedDimension(FieldLimit clause, VectorField field, String fixes) {
		String name = ModelUtil.fieldName(field);
		if (field.getDimension() <= 0) {
			throw Unsupported.of("vector_dim on vector field " + name + " without dim; declare the field's dim");
		}
		if (clause.getValue() < field.getDimension()) {
			throw Unsupported.of("vector_dim " + clause.getValue() + " on vector field " + name + " of dim " + field.getDimension()
					+ "; " + fixes + " fixes the dimension. Raise the limit to at least " + field.getDimension() + ", or omit it");
		}
	}

	/** Refuses a field added by alter that declares a limit: the runtime reads the limits of the collection declaration. */
	public static void added(Field field) {
		if (!field.getLimits().isEmpty() || (field instanceof PayloadField payload && ModelUtil.written(payload, "maxLength"))) {
			throw Unsupported.of(ADDED_FIELD);
		}
	}

	private static void subFields(PayloadField field) {
		for (Field sub : field.getSubFields()) {
			if (!sub.getLimits().isEmpty()) {
				throw Unsupported.of("field limits on sub-field " + ModelUtil.fieldName(sub)
						+ "; the runtime checks the limits of top-level fields before each write");
			}
			if (sub instanceof PayloadField payload) {
				subFields(payload);
			}
		}
	}
}
