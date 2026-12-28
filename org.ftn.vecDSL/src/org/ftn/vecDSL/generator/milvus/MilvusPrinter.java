package org.ftn.vecDSL.generator.milvus;

import java.util.LinkedHashMap;
import java.util.Map;
import java.util.Set;

import org.ftn.vecDSL.generator.code.Code.Entries;
import org.ftn.vecDSL.generator.code.Program;

/** Renders a Milvus program for one host language and its Milvus SDK. */
public interface MilvusPrinter {

	String VENDOR = "milvus";
	String URI_VARIABLE = "VECDSL_MILVUS_URI";

	/** Folder name under the vendor output folder, for example python. */
	String language();

	/** Generated files by path relative to the language folder. */
	Map<String, String> files(Program program, MilvusManifest manifest);

	/** The runtime reads that take the INT64 field names on the native path (MAPPING.md note 11). */
	Set<String> INTEGER_READS = Set.of("hits", "scroll", "get_rows", "sample_rows");

	/**
	 * The arguments of a runtime call without the INT64 field names, which only the TypeScript runtime reads (the Node SDK
	 * returns 64-bit integers as text; pymilvus and the Java SDK give numbers), so the Python and Java programs print as before.
	 */
	static Entries withoutIntegers(String op, Entries args) {
		if (!INTEGER_READS.contains(op) || !args.has("integers")) {
			return args;
		}
		Map<String, org.ftn.vecDSL.generator.code.Code.Expr> kept = new LinkedHashMap<>(args.entries());
		kept.remove("integers");
		return new Entries(kept);
	}
}
