package org.ftn.vecDSL.generator.common;

import java.util.Set;

import org.eclipse.xtext.EcoreUtil2;
import org.ftn.vecDSL.util.ModelUtil;
import org.ftn.vecDSL.vecDSL.BulkImport;
import org.ftn.vecDSL.vecDSL.EConflictPolicy;
import org.ftn.vecDSL.vecDSL.EFieldLimit;
import org.ftn.vecDSL.vecDSL.EScalarDType;
import org.ftn.vecDSL.vecDSL.InlineRecords;
import org.ftn.vecDSL.vecDSL.Insert;
import org.ftn.vecDSL.vecDSL.Method;
import org.ftn.vecDSL.vecDSL.PayloadField;
import org.ftn.vecDSL.vecDSL.Upsert;
import org.ftn.vecDSL.vecDSL.VectorCollection;

/**
 * The keys a target gives the records of an {@code auto-id} collection (SEMANTICS.md section 6, VectorCollection): whole
 * numbers of a sequence on the server, or UUIDs. The runtimes know the keys before they write, so an insert
 * returns them in the order of its records and a repeated request cannot store a record under a second key.
 */
public enum AutoKey {

	/** Whole numbers of a sequence on the server, for an int, int8 or bigint key. */
	SEQUENCE,

	/** UUIDs as text of 36 characters, for a varchar, text or uuid key. */
	UUID;

	private static final int UUID_LENGTH = 36;
	private static final Set<EScalarDType> WHOLE = Set.of(EScalarDType.INT, EScalarDType.INT8, EScalarDType.BIGINT);

	/**
	 * How the target generates the keys of a collection, or null for a collection without auto-id. Refuses a key the target
	 * cannot generate: a text field too short for a UUID, or a whole number where {@code noSequence} says why the target
	 * has none (null: it has sequences).
	 */
	public static AutoKey of(VectorCollection collection, String noSequence) {
		if (!collection.isAutoId() || !(collection.getPrimaryKey() instanceof PayloadField key)) {
			return null;
		}
		String name = ModelUtil.fieldName(key);
		if (key.getDefaultValue() != null) {
			throw Unsupported.of("auto-id with a default on the key " + name + "; the generated key takes its place. Leave the default out");
		}
		if (WHOLE.contains(key.getType())) {
			if (noSequence != null) {
				throw Unsupported.of("auto-id with the " + key.getType().getLiteral() + " key " + name + "; " + noSequence
						+ ". Declare the key varchar or uuid, or leave auto-id out and write the key in every record");
			}
			return SEQUENCE;
		}
		boolean shorter = ModelUtil.written(key, "maxLength") && key.getMaxLength() < UUID_LENGTH
				|| key.getLimits().stream().anyMatch(limit -> limit.getType() == EFieldLimit.MAX_SIZE && limit.getValue() < UUID_LENGTH);
		if (shorter) {
			throw Unsupported.of("auto-id with the key " + name + ", which is shorter than the " + UUID_LENGTH
					+ " characters of a generated UUID; declare it with max-length " + UUID_LENGTH + " or more");
		}
		return UUID;
	}

	/** Refuses the writes that cannot leave the key to the target. The runtimes refuse the records of a file or a parameter that hold one. */
	static void check(Method statement) {
		for (Upsert upsert : EcoreUtil2.eAllOfType(statement, Upsert.class)) {
			if (upsert.getCollection().isAutoId()) {
				throw Unsupported.of("an upsert into the auto-id collection " + upsert.getCollection().getName() + ", whose records bring no key by which"
						+ " one could replace another; insert new records, and update stored ones by the keys the insert returned");
			}
		}
		for (Insert insert : EcoreUtil2.eAllOfType(statement, Insert.class)) {
			if (insert.getCollection().isAutoId()) {
				policy(insert.getCollection(), ModelUtil.written(insert, "onConflict") ? insert.getOnConflict() : EConflictPolicy.ERROR);
				if (insert.getSource() instanceof InlineRecords records && records.getRecords().stream().flatMap(record -> record.getEntries().stream())
						.anyMatch(entry -> entry.getField() == insert.getCollection().getPrimaryKey())) {
					throw Unsupported.of("a record with the key " + ModelUtil.fieldName(insert.getCollection().getPrimaryKey()) + " for the auto-id collection "
							+ insert.getCollection().getName() + ", which generates its keys; leave the key out of the record, or auto-id out of the collection");
				}
			}
		}
		for (BulkImport load : EcoreUtil2.eAllOfType(statement, BulkImport.class)) {
			if (load.getCollection().isAutoId()) {
				policy(load.getCollection(), ModelUtil.written(load, "onConflict") ? load.getOnConflict() : EConflictPolicy.ERROR);
			}
		}
	}

	private static void policy(VectorCollection collection, EConflictPolicy policy) {
		if (policy != EConflictPolicy.ERROR) {
			throw Unsupported.of("on-conflict " + policy.getLiteral() + " for the auto-id collection " + collection.getName()
					+ ", whose generated keys meet no stored record; leave on-conflict out");
		}
	}
}
