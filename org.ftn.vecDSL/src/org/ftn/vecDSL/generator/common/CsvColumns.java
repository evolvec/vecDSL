package org.ftn.vecDSL.generator.common;

import java.util.ArrayList;
import java.util.List;

import org.eclipse.xtext.EcoreUtil2;
import org.ftn.vecDSL.generator.code.Code;
import org.ftn.vecDSL.generator.code.Code.Entries;
import org.ftn.vecDSL.util.ModelUtil;
import org.ftn.vecDSL.vecDSL.AddFieldOp;
import org.ftn.vecDSL.vecDSL.Alter;
import org.ftn.vecDSL.vecDSL.Create;
import org.ftn.vecDSL.vecDSL.Field;
import org.ftn.vecDSL.vecDSL.PayloadField;
import org.ftn.vecDSL.vecDSL.RenameFieldOp;
import org.ftn.vecDSL.vecDSL.Script;
import org.ftn.vecDSL.vecDSL.VectorCollection;

/**
 * How the runtimes read the cells of a CSV import: {@code integer}, {@code number}, {@code boolean}, {@code json}
 * (vectors, arrays, structs and json fields) or {@code text} per field, so that a CSV record equals the JSON record with
 * the same values. The fields are those of the collection, with the fields the script adds and the names it gives them.
 */
public final class CsvColumns {

	private CsvColumns() {
	}

	/** The kind of every field by name, for the {@code columns} argument of the runtimes' record reader. */
	public static Entries of(VectorCollection collection) {
		Entries result = Code.entries();
		for (Field field : collection.getFields()) {
			result.put(ModelUtil.fieldName(field), Code.text(kind(field)));
		}
		Script script = EcoreUtil2.getContainerOfType(collection, Script.class);
		for (Alter alter : in(script, Alter.class)) {
			if (alter.getTarget() == collection) {
				for (var operation : alter.getOperations()) {
					if (operation instanceof AddFieldOp add) {
						result.put(ModelUtil.fieldName(add.getNewField()), Code.text(kind(add.getNewField())));
					} else if (operation instanceof RenameFieldOp rename) {
						result.put(rename.getNewName(), Code.text(kind(rename.getField())));
					}
				}
			}
		}
		for (Create create : in(script, Create.class)) {
			if (create.getDefinition() instanceof Field field && create.eContainer() instanceof Create outer
					&& (outer.getTarget() == collection || outer.getDefinition() == collection)) {
				result.put(ModelUtil.fieldName(field), Code.text(kind(field)));
			}
		}
		return result;
	}

	private static <T extends org.eclipse.emf.ecore.EObject> List<T> in(Script script, Class<T> type) {
		return script == null ? new ArrayList<>() : EcoreUtil2.getAllContentsOfType(script, type);
	}

	private static String kind(Field field) {
		if (!(field instanceof PayloadField payload)) {
			return "json";
		}
		if (payload.isNested() || !payload.getSubFields().isEmpty()) {
			return "json";
		}
		return switch (payload.getType()) {
		case INT, BIGINT, INT8 -> "integer";
		case FLOAT, DOUBLE -> "number";
		case BOOL -> "boolean";
		case JSON, ARRAY, MAP, STRUCT, GEO_POINT, GEOMETRY -> "json";
		default -> "text";
		};
	}
}
