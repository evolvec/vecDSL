package org.ftn.vecDSL.generator.vespa

import java.util.List
import java.util.Map
import java.util.Set
import org.eclipse.emf.ecore.EObject
import org.eclipse.xtext.EcoreUtil2
import org.ftn.vecDSL.generator.code.Code
import org.ftn.vecDSL.generator.code.Code.Entries
import org.ftn.vecDSL.generator.code.Code.Stmt
import org.ftn.vecDSL.generator.common.Unsupported
import org.ftn.vecDSL.generator.vespa.VespaPackage.Field
import org.ftn.vecDSL.generator.vespa.VespaPackage.Hnsw
import org.ftn.vecDSL.generator.vespa.VespaPackage.Rank
import org.ftn.vecDSL.generator.vespa.VespaPackage.Schema
import org.ftn.vecDSL.util.ModelUtil
import org.ftn.vecDSL.vecDSL.Analyzer
import org.ftn.vecDSL.vecDSL.Database
import org.ftn.vecDSL.vecDSL.EIndexFamily
import org.ftn.vecDSL.vecDSL.EMetric
import org.ftn.vecDSL.vecDSL.EPayloadIndexKind
import org.ftn.vecDSL.vecDSL.EQuantizationKind
import org.ftn.vecDSL.vecDSL.EScalarDType
import org.ftn.vecDSL.vecDSL.EVectorDType
import org.ftn.vecDSL.vecDSL.ExtParam
import org.ftn.vecDSL.vecDSL.Literal
import org.ftn.vecDSL.vecDSL.NumberLit
import org.ftn.vecDSL.vecDSL.PayloadField
import org.ftn.vecDSL.vecDSL.PayloadIndex
import org.ftn.vecDSL.vecDSL.PhasedRankProfile
import org.ftn.vecDSL.vecDSL.Script
import org.ftn.vecDSL.vecDSL.SetPropertyOp
import org.ftn.vecDSL.vecDSL.StringLit
import org.ftn.vecDSL.vecDSL.Update
import org.ftn.vecDSL.vecDSL.VectorCollection
import org.ftn.vecDSL.vecDSL.VectorField
import org.ftn.vecDSL.vecDSL.VectorIndex

import static org.ftn.vecDSL.generator.code.Code.*
import static org.ftn.vecDSL.util.ModelUtil.written

/**
 * The application package of the program as its statements leave it: one schema per collection (document type), evolved by the
 * alter statements before each statement, and the ordered set of document types the program has deployed. Every DDL statement
 * deploys the whole package as it stands after the statement.
 */
class VespaSchema {

	public static val NO_EMBEDDER = 'generated programs deploy no models: an embedder is a component in services.xml whose model files must be in the application package'
	public static val NO_MODELS = '; ' + NO_EMBEDDER
	public static val NO_DISK_SETTING = 'on-disk; Vespa keeps attributes in memory unless they are paged (attribute: paged), which the generated programs do not write. Omit on-disk'

	static val NUMBERS = #{EScalarDType.INT -> 'int', EScalarDType.BIGINT -> 'long', EScalarDType.INT8 -> 'byte', EScalarDType.FLOAT -> 'float',
		EScalarDType.DOUBLE -> 'double'}
	static val STRINGS = #[EScalarDType.VARCHAR, EScalarDType.TEXT, EScalarDType.UUID, EScalarDType.DATE, EScalarDType.DATETIME, EScalarDType.TIMESTAMPTZ]
	static val KEYS = #[EScalarDType.INT, EScalarDType.BIGINT, EScalarDType.INT8, EScalarDType.VARCHAR, EScalarDType.TEXT, EScalarDType.UUID]
	static val CELLS = #{'float_vector' -> 'float', 'bfloat16_vector' -> 'bfloat16', 'float64_vector' -> 'double', 'int8_vector' -> 'int8'}
	static val MULTI_CELLS = #{'float_vector' -> 'float', 'bfloat16_vector' -> 'bfloat16', 'float64_vector' -> 'double'}
	static val METRICS = #{'cosine' -> 'angular', 'euclidean' -> 'euclidean', 'dot' -> 'dotproduct', 'hamming' -> 'hamming'}

	val List<String> notes
	val Set<VectorCollection> tenanted = newHashSet
	val Set<VectorCollection> namespaced = newHashSet
	val Set<VectorCollection> expiring = newHashSet
	val Set<VectorCollection> versioned = newHashSet
	val Map<VectorCollection, Schema> evolved = newHashMap
	val Map<VectorCollection, Map<String, String>> renames = newHashMap
	val Map<String, Schema> deployed = newLinkedHashMap
	var declaring = false

	new(List<String> notes, Script script) {
		this.notes = notes
		for (object : script.eAllContents.toIterable) slices(object)
	}

	/**
	 * Hidden attributes a collection needs, decided from the whole script: tenant and namespace slices of its statements, an expiry
	 * time when a statement gives it a ttl, a version counter when an update checks if-version.
	 */
	def private void slices(EObject object) {
		val collection = ModelUtil.targetCollection(object)
		if (collection === null) return;
		val tenant = object.eClass.getEStructuralFeature('tenant')
		if (tenant !== null && object.eGet(tenant) !== null) tenanted += collection
		val namespace = object.eClass.getEStructuralFeature('namespace')
		if (namespace !== null && namespace.EType.name == 'EString' && object.eGet(namespace) !== null) namespaced += collection
		if (written(object, 'ttlSeconds')) expiring += collection
		if (object instanceof SetPropertyOp && (object as SetPropertyOp).property.literal == 'ttl') expiring += collection
		if (object instanceof Update && written(object, 'ifVersion')) versioned += collection
	}

	def Schema schema(VectorCollection c) {
		evolved.get(c) ?: declared(c)
	}

	/**
	 * The document type of a collection, from the names alone (as earlier alters left them): what a drop needs. A drop has to reach a
	 * collection an earlier program left on the server, so it does not depend on whether this target can create the declaration.
	 */
	def String placeOf(VectorCollection c) {
		val known = evolved.get(c)
		if (known === null) documentType(c) else known.name
	}

	def void evolve(VectorCollection c, Schema schema) {
		if (schema === null) {
			evolved.remove(c)
			renames.remove(c)
		} else {
			evolved.put(c, schema)
		}
	}

	def void rename(VectorCollection c, String field, String newName) {
		val map = renames.computeIfAbsent(c)[newHashMap]
		for (entry : map.entrySet) if (entry.value == field) entry.value = newName
		if (!map.containsValue(newName)) map.put(field, newName)
	}

	/** The document field name of a declared field, after the renames of earlier alter statements. */
	def String name(VectorCollection c, org.ftn.vecDSL.vecDSL.Field field) {
		val declared = ModelUtil.fieldName(field)
		renames.get(c)?.get(declared) ?: declared
	}

	def boolean isExpiring(VectorCollection c) {
		expiring.contains(c)
	}

	def boolean isVersioned(VectorCollection c) {
		versioned.contains(c)
	}

	/** The document type of a collection: its name, after the logical database's name and an underscore. */
	def static String documentType(VectorCollection c) {
		val database = EcoreUtil2.getContainerOfType(c, Database)
		val type = if (database === null) c.name else database.name + '_' + c.name
		if (!VespaPackage.identifier(type)) throw Unsupported.of('the document type name ' + type + '; schema names are identifiers')
		type
	}

	def private Schema declared(VectorCollection c) {
		val key = c.primaryKey
		if (!(key instanceof PayloadField) || !KEYS.contains((key as PayloadField).type)) {
			throw Unsupported.of('a primary key of type ' + (if (key instanceof PayloadField) (key as PayloadField).type.literal else 'vector')
				+ '; the generator keys documents by an integer, text or uuid field, which becomes the user part of the document id')
		}
		val List<Field> fields = newArrayList
		for (field : c.fields) fields += fieldsOf(c, field)
		val keyName = ModelUtil.fieldName(key)
		fields.replaceAll[f | if (f.name == keyName) f.searchable else f]
		if (!c.tenants.empty || tenanted.contains(c)) fields += hidden(VespaPackage.TENANT)
		if (!c.namespaces.empty || namespaced.contains(c)) fields += hidden(VespaPackage.NAMESPACE)
		if (!ModelUtil.partitions(c).empty) fields += hidden(VespaPackage.PARTITION)
		if (versioned.contains(c)) fields += new Field(VespaPackage.VERSION, 'long', 'NUMERIC', false, true, null, null, null)
		val Map<String, Double> bm25 = newLinkedHashMap
		val analyzer = analyzerOf(c)
		if (analyzer !== null && written(analyzer, 'bm25K1')) bm25.put('k1', analyzer.bm25K1)
		if (analyzer !== null && written(analyzer, 'bm25B')) bm25.put('b', analyzer.bm25B)
		val result = new Schema(documentType(c), keyName, NUMBERS.containsKey((key as PayloadField).type), fields, bm25, false, ranks(c))
		if (expiring.contains(c)) result.expiringNow else result
	}

	/** Rank profiles declared in the collection's extension vespa blocks; other extension items are rejected by name. */
	def private List<Rank> ranks(VectorCollection c) {
		val List<Rank> result = newArrayList
		for (block : c.extensions.filter[vendor == VespaGenerator.VENDOR]) {
			for (item : block.items) {
				switch item {
					PhasedRankProfile: result += rank(item)
					ExtParam: throw Unsupported.of('extension parameter ' + (item.key ?: item.quotedKey) + ' on a collection')
					default: throw Unsupported.of(item.eClass.name + ' on a collection; a Vespa collection extension declares rank profiles')
				}
			}
		}
		result
	}

	def private Rank rank(PhasedRankProfile profile) {
		if (profile.name.startsWith('vecdsl_')) throw Unsupported.of('the rank profile name ' + profile.name + '; the prefix vecdsl_ is reserved for the generator\'s rank profiles')
		if (profile.model !== null) throw Unsupported.of("the model of rank profile " + profile.name + '; generated programs deploy no models: an onnx-model needs its model file in the application package')
		val Map<String, String> functions = newLinkedHashMap
		for (fn : profile.functions) functions.put(fn.name, fn.expression)
		val List<String> matchFeatures = newArrayList
		val List<String> summaryFeatures = newArrayList
		val Map<String, String> settings = newLinkedHashMap
		for (param : profile.params) {
			val key = param.key ?: param.quotedKey
			switch key {
				case 'match_features': matchFeatures += features(param.value, key)
				case 'summary_features': summaryFeatures += features(param.value, key)
				case 'num_threads_per_search': {
					if (!(param.value instanceof NumberLit)) throw Unsupported.of('num_threads_per_search that is not a number')
					settings.put('num-threads-per-search', VespaPackage.number((param.value as NumberLit).value))
				}
				default: throw Unsupported.of('the rank profile parameter ' + key + '; keep_rank_count and rank_score_drop_limit belong to the phases of a Vespa profile, which the generated programs do not write. Omit the parameter: num_threads_per_search, match_features and summary_features are the profile settings the generator writes')
			}
		}
		val List<String> inputs = newArrayList
		for (input : profile.inputs) inputs += 'query(' + input.name + ') ' + input.tensorType
		new Rank(profile.name, profile.parent?.name, inputs, functions, profile.firstPhase, profile.secondPhase, profile.globalPhase,
			if (written(profile, 'rerankCount')) profile.rerankCount else null, matchFeatures, summaryFeatures, settings)
	}

	def private List<String> features(Literal value, String key) {
		if (!(value instanceof StringLit)) throw Unsupported.of(key + ' that is not a string of feature names')
		(value as StringLit).value.trim.split('\\s+').toList
	}

	/** Whether a declared rank profile, or one it inherits, has the input query(vecdsl_q) a nearest-neighbour query sends. */
	def static boolean takesQueryVector(PhasedRankProfile profile) {
		var walked = profile
		while (walked !== null) {
			if (walked.inputs.exists[name == VespaPackage.QUERY_TENSOR]) return true
			walked = walked.parent
		}
		false
	}

	def private Field hidden(String name) {
		new Field(name, 'string', 'STRING', false, true, null, null, null)
	}

	/** The analyzer of the collection's full-text fields; Vespa's linguistics applies one processing to every text field. */
	def Analyzer analyzerOf(VectorCollection c) {
		val used = ModelUtil.payloadFields(c).filter[fullText(c, it)].map[analyzer].filterNull.toSet
		used += c.indexes.filter(PayloadIndex).filter[kind == EPayloadIndexKind.FULL_TEXT].map[analyzer].filterNull
		if (used.size > 1 && (used.map[language].toSet.size > 1 || used.map[bm25K1].toSet.size > 1 || used.map[bm25B].toSet.size > 1)) {
			throw Unsupported.of('full-text fields with different analyzers; Vespa would carry them with set_language per field and a rank profile per analyzer setting, which the generated programs do not write. Give every full-text field of the collection the same analyzer')
		}
		val analyzer = used.head
		if (analyzer !== null) checkAnalyzer(analyzer)
		analyzer
	}

	def static void checkAnalyzer(Analyzer analyzer) {
		val tokenizer = analyzer.tokenizer.literal
		if (tokenizer != 'standard' && tokenizer != 'language') {
			throw Unsupported.of('the ' + tokenizer + ' tokenizer; Vespa would carry it with a linguistics component or match settings per field (match: exact for keyword, match: gram for ngram), which the generated programs do not write. Use the standard tokenizer, or a string field without full-text for exact matching')
		}
		if (!analyzer.resources.empty) throw Unsupported.of('analyzer resources; the generated application package holds no component that reads a file, only the default linguistics. Omit the resources')
		if (analyzer.language !== null && !#['en', 'english'].contains(analyzer.language.toLowerCase)) {
			throw Unsupported.of('the language ' + analyzer.language + '; Vespa would carry it with set_language in the indexing statements and the query language, which the generated programs do not write. Use language "en"')
		}
		if (written(analyzer, 'stopwords') && analyzer.stopwords != 'none') {
			throw Unsupported.of('stopwords ' + analyzer.stopwords + '; Vespa removes no stop words when indexing, and a query rewrite of the stop words would carry them, which the generated programs do not write. Omit the stopwords (BM25 gives frequent words a low weight)')
		}
		for (filter : analyzer.filters) checkFilter(filter.type.literal)
	}

	/** Filters Vespa's default linguistics applies: lowercasing and stemming (stemming: best); stop with the list none. */
	def static void checkFilter(String filter) {
		switch filter {
			case 'lowercase',
			case 'stemmer',
			case 'stop': {}
			case 'ascii_folding': {}
			default: throw Unsupported.of('the ' + filter + ' filter; Vespa would carry it with a custom linguistics component, which the generated programs do not write. Use the lowercase and stemmer filters, which Vespa\'s default linguistics applies')
		}
	}

	def boolean fullText(VectorCollection c, PayloadField field) {
		field.fullText || field.documentBody || field.analyzer !== null
			|| c.indexes.filter(PayloadIndex).exists[target.field === field && kind == EPayloadIndexKind.FULL_TEXT]
	}

	/** The schema fields of one declared field: a document field, and for a full-text field its exact companion attribute. */
	def List<Field> fieldsOf(VectorCollection c, org.ftn.vecDSL.vecDSL.Field field) {
		val named = name(c, field)
		if (VespaPackage.RESERVED.contains(named.toLowerCase)) {
			throw Unsupported.of('the field name ' + named + '; Vespa reserves it (Schema.RESERVED_NAMES of config-model)')
		}
		if (named.startsWith('vecdsl_')) throw Unsupported.of('the field name ' + named + '; the prefix vecdsl_ is reserved for the generator\'s hidden fields')
		switch field {
			VectorField: vectorFields(c, field, named)
			PayloadField: payloadFields(c, field, named)
		}
	}

	def private List<Field> payloadFields(VectorCollection c, PayloadField field, String name) {
		declaredNote(field, 'nullable', 'maxLength', 'defaultValue')
		if (!field.limits.empty) throw Unsupported.of('field limits; Vespa validates the value types of a document, not their sizes')
		if (structArray(field)) return #[structs(c, field, name)]
		if (!field.subFields.empty) throw Unsupported.of('sub-fields of field ' + name + '; Vespa would carry them as struct fields with struct-field attributes, which the generated programs do not write. Declare the sub-fields as top-level fields, or the field as an array of structs (element-type struct)')
		val type = field.type
		val indexed = c.indexes.filter(PayloadIndex).exists[target.field === field]
		if (NUMBERS.containsKey(type)) return #[new Field(name, NUMBERS.get(type), 'NUMERIC', false, indexed, null, null, null)]
		if (type == EScalarDType.BOOL) return #[new Field(name, 'bool', 'BOOL', false, indexed, null, null, null)]
		if (STRINGS.contains(type)) {
			if (fullText(c, field)) {
				if (type != EScalarDType.VARCHAR && type != EScalarDType.TEXT) throw Unsupported.of('full-text search on ' + type.literal + ' field ' + name)
				analyzerOf(c)
				return #[new Field(name, 'string', 'TEXT', false, false, null, null, null),
					new Field(VespaPackage.EXACT + name, 'string', 'STRING', false, false, null, null, name)]
			}
			return #[new Field(name, 'string', 'STRING', false, indexed, null, null, null)]
		}
		switch type {
			case ARRAY: {
				if (!written(field, 'elementType')) throw Unsupported.of('array field ' + name + ' without element-type')
				val element = field.elementType
				if (NUMBERS.containsKey(element)) return #[new Field(name, 'array<' + NUMBERS.get(element) + '>', 'NUMERIC', true, indexed, null, null, null)]
				if (element == EScalarDType.BOOL) return #[new Field(name, 'array<bool>', 'BOOL', true, indexed, null, null, null)]
				if (STRINGS.contains(element)) return #[new Field(name, 'array<string>', 'STRING', true, indexed, null, null, null)]
				throw Unsupported.of('arrays of ' + element.literal + ' in field ' + name + '; which the generated programs do not write for this element type. Use arrays of numbers, bool or strings, or element-type struct (an array of structs)')
			}
			case JSON,
			case MAP,
			case STRUCT: throw Unsupported.of(type.literal + ' field ' + name + '; Vespa would carry it as a struct or map<string,string> field with struct-field attributes, which the generated programs do not write. Declare its members as top-level fields, or as an array of structs')
			case GEO_POINT: throw Unsupported.of('geo_point field ' + name + '; Vespa would carry it as a position field with the geoLocation operator, which the generated programs do not write. Store latitude and longitude as two float fields')
			case GEOMETRY: throw Unsupported.of('geometry field ' + name + '; Vespa stores points (the position type) but no shapes, so it has no spatial relation operators')
			case BYTES: throw Unsupported.of('bytes field ' + name + '; Vespa would carry it as a raw field (summary only), which the generated programs do not write. Store the value as a base64 string field')
			default: throw Unsupported.of(type.literal + ' field ' + name + '; Vespa documents hold no media values (the client stores media elsewhere)')
		}
	}

	/** An array of structs with declared sub-fields: the field an element condition (within, any) tests (MAPPING.md note 45). */
	def static boolean structArray(PayloadField field) {
		field.type == EScalarDType.ARRAY && written(field, 'elementType') && field.elementType == EScalarDType.STRUCT && !field.subFields.empty
	}

	/**
	 * array<vecdsl_struct_<f>> with one struct-field attribute per member (MAPPING.md note 45): numbers, bool and strings (exact,
	 * cased, as the other string attributes). Members are matched by sameElement; full-text, vector, array and nested members
	 * have no struct-field attribute and are refused.
	 */
	def private Field structs(VectorCollection c, PayloadField field, String name) {
		if (c.indexes.filter(PayloadIndex).exists[target.field === field]) {
			throw Unsupported.of('a payload index on the array of structs ' + name + '; its members are attributes already')
		}
		val List<Field> members = newArrayList
		for (sub : field.subFields) {
			val member = ModelUtil.fieldName(sub)
			if (VespaPackage.RESERVED.contains(member.toLowerCase) || member.startsWith('vecdsl_')) {
				throw Unsupported.of('the member name ' + member + ' in ' + name + '; Vespa or the generator reserves it')
			}
			if (!(sub instanceof PayloadField)) {
				throw Unsupported.of('vector member ' + member + ' of ' + name + "; a struct-field attribute holds primitive values only, and 'using' names vectors of the collection, not of an element")
			}
			val p = sub as PayloadField
			if (!p.subFields.empty || p.type == EScalarDType.ARRAY || p.type == EScalarDType.STRUCT || p.type == EScalarDType.MAP || p.type == EScalarDType.JSON) {
				throw Unsupported.of('member ' + member + ' of ' + name + ', which is not a primitive value; struct-field attributes are supported for primitive types only (schemas.html#struct-field)')
			}
			if (fullText(c, p)) throw Unsupported.of('full-text member ' + member + ' of ' + name + '; arrays of structs can only be used for matching and filtering on attributes (schemas.html#struct-field)')
			if (!p.limits.empty) throw Unsupported.of('field limits; Vespa validates the value types of a document, not their sizes')
			members += if (NUMBERS.containsKey(p.type)) new Field(member, NUMBERS.get(p.type), 'NUMERIC', false, false, null, null, null)
				else if (p.type == EScalarDType.BOOL) new Field(member, 'bool', 'BOOL', false, false, null, null, null)
				else if (STRINGS.contains(p.type)) new Field(member, 'string', 'STRING', false, false, null, null, null)
				else throw Unsupported.of(p.type.literal + ' member ' + member + ' of ' + name + '; struct-field attributes hold numbers, booleans and strings')
		}
		new Field(name, 'array<' + VespaPackage.STRUCT + name + '>', 'STRUCTS', true, false, null, null, null, members, null)
	}

	def private Field vectorField(VectorCollection c, VectorField field, String name) {
		if (field.model !== null || ModelUtil.producingFunction(c, field) !== null) throw Unsupported.of('server-side embedding of ' + name + NO_MODELS)
		if (field.onDisk) throw Unsupported.of(NO_DISK_SETTING)
		declaredNote(field, 'normalized', 'nullable')
		val type = field.type.literal
		if (field.multiVector) return multiVector(c, field, name)
		if (type == 'sparse_float_vector') return sparseVector(c, field, name)
		if (type == 'binary_vector') return binaryVector(c, field, name)
		val cell = CELLS.get(type)
		if (cell === null) {
			throw Unsupported.of(type + ' fields; Vespa tensor cells are double, float, bfloat16 or int8 (no float16 and no unsigned int8)')
		}
		if (field.dimension <= 0) throw Unsupported.of('vector field ' + name + ' without dim')
		if (!field.limits.empty) throw Unsupported.of('field limits; Vespa validates the value types of a document, not their sizes')
		val index = ModelUtil.vectorIndex(c, field)
		new Field(name, 'tensor<' + cell + '>(x[' + field.dimension + '])', 'TENSOR', false, false, distanceMetric(field, index), hnsw(index), null)
	}

	/** tensor<float>(t{}), ranked by the dot product over the shared dimensions (MAPPING.md note 51). */
	def private Field sparseVector(VectorCollection c, VectorField field, String name) {
		val index = ModelUtil.vectorIndex(c, field)
		val metric = metric(field, index)
		if (metric != 'dot') throw Unsupported.of('the ' + metric + ' metric on sparse field ' + name + '; the generator scores a sparse vector by the dot product. Write metric dot, or no metric')
		if (written(field, 'modifier') && field.modifier.literal == 'idf') throw Unsupported.of('the idf modifier on ' + name + '; Vespa ranks the weights as given and keeps no document frequency of a tensor label. Write the weights with idf applied')
		if (!field.limits.empty) throw Unsupported.of('field limits; Vespa validates the value types of a document, not their sizes')
		if (index !== null && index.family != EIndexFamily.AUTO && index.family != EIndexFamily.SPARSE_INVERTED) {
			throw Unsupported.of(index.family.literal + ' index on sparse field ' + name + '; the generator finds the records of a sparse search with an inverted list of their dimensions. Write family sparse_inverted, or no family')
		}
		checkUngraphed(index, name)
		new Field(name, 'tensor<float>(t{})', 'SPARSE', false, false, 'dotproduct', null, null)
	}

	/** tensor<float>(p{},x[dim]), one block per vector, ranked by max_sim (MAPPING.md note 51). */
	def private Field multiVector(VectorCollection c, VectorField field, String name) {
		val index = ModelUtil.vectorIndex(c, field)
		val cell = MULTI_CELLS.get(field.type.literal)
		if (cell === null) throw Unsupported.of('a multi-vector of ' + field.type.literal + ' in field ' + name + '; the generator ranks multi-vectors of float, bfloat16 and float64 values. Declare one of these types')
		if (field.dimension <= 0) throw Unsupported.of('vector field ' + name + ' without dim')
		if (!field.limits.empty) throw Unsupported.of('field limits; Vespa validates the value types of a document, not their sizes')
		if (index !== null && index.family != EIndexFamily.AUTO && index.family != EIndexFamily.FLAT) {
			throw Unsupported.of(index.family.literal + ' index on multi-vector field ' + name + '; Vespa\'s HNSW index finds the records nearest to one query vector, not those with the best max_sim, so the generator ranks every record. Write family flat, or no index')
		}
		checkUngraphed(index, name)
		new Field(name, 'tensor<' + cell + '>(p{},x[' + field.dimension + '])', 'MULTI', false, false, distanceMetric(field, index), null, null)
	}

	/** Settings that belong to an HNSW graph or a companion, on an index that ranks every selected record. */
	def private void checkUngraphed(VectorIndex index, String name) {
		if (index === null) return;
		if (index.quantization !== null && index.quantization.type != EQuantizationKind.NONE) throw Unsupported.of('quantization of ' + name + '; its searches rank the stored values of every selected record and have no graph to quantize. Omit the quantization')
		if (written(index, 'maxDegree') || written(index, 'buildCandidates') || written(index, 'searchCandidates')) throw Unsupported.of('graph settings on the index of ' + name + ', whose searches use no graph. Omit them')
		hnsw(index, true)
	}

	/** tensor<int8>(x[dim/8]) of packed bits, most significant bit first, with the hamming distance (MAPPING.md note 51). */
	def private Field binaryVector(VectorCollection c, VectorField field, String name) {
		val index = ModelUtil.vectorIndex(c, field)
		val metric = metric(field, index)
		if (metric != 'hamming') throw Unsupported.of('the ' + metric + ' metric on binary field ' + name + '; Vespa compares packed bits with the hamming distance. Write metric hamming')
		if (field.dimension <= 0 || field.dimension % 8 != 0) throw Unsupported.of('binary field ' + name + ' with dim ' + field.dimension + '; an int8 cell holds 8 dimensions, so the dimension must be a multiple of 8')
		if (!field.limits.empty) throw Unsupported.of('field limits; Vespa validates the value types of a document, not their sizes')
		new Field(name, 'tensor<int8>(x[' + (field.dimension / 8) + '])', 'PACKED', false, false, 'hamming', hnsw(index), null)
	}

	/**
	 * The schema fields of a vector field: the field, a sparse or multi-vector field with the companion that selects its records
	 * (MAPPING.md note 51), and for a quantized index its companion, which carries the HNSW index
	 * while the field keeps the stored values every score is computed from (MAPPING.md note 46).
	 */
	def private List<Field> vectorFields(VectorCollection c, VectorField field, String name) {
		val index = ModelUtil.vectorIndex(c, field)
		val q = index?.quantization
		val plain = vectorField(c, field, name)
		if (plain.form == 'sparse') return #[plain, new Field(VespaPackage.DIMS + name, 'array<long>', 'NUMERIC', true, true, null, null, null, #[], 'dims')]
		if (plain.form == 'multi') return #[plain, new Field(VespaPackage.ROWS + name, 'int', 'NUMERIC', false, true, null, null, null, #[], 'rows')]
		if (q === null || q.type == EQuantizationKind.NONE) return #[plain]
		val metric = metric(field, index)
		if (q.type == EQuantizationKind.PRODUCT) throw Unsupported.of('product quantization; Vespa stores tensor cells as double, float, bfloat16 or int8 and has no product quantizer')
		if (written(q, 'truncateDimension')) throw Unsupported.of('truncate-dim; a Vespa tensor field has one fixed dimension, and a truncated companion would need a second query tensor of another size')
		if (written(q, 'subvectors')) throw Unsupported.of('subvectors; Vespa has no product quantizer')
		if (!q.extensions.empty) throw Unsupported.of('extension items on a quantization; Vespa quantization is a companion field the generator declares')
		if (metric == 'hamming') throw Unsupported.of('quantization of a hamming field; its int8 cells are packed bits already')
		if (index.family == EIndexFamily.FLAT) throw Unsupported.of('quantization on a flat index; an exact search reads the stored vectors and has no index to quantize')
		declaredNote(q, 'keepOriginals')
		val hnsw = hnsw(index)
		val doc = plain.indexed(plain.metric, null)
		val dim = field.dimension
		if (q.type == EQuantizationKind.BINARY) {
			if (written(q, 'bits') && q.bits != 1.0) throw Unsupported.of('binary quantization with ' + VespaPackage.number(q.bits) + ' bits; pack_bits packs one bit per dimension')
			if (dim % 8 != 0) throw Unsupported.of('binary quantization of ' + dim + ' dimensions; pack_bits packs 8 dimensions into each int8 cell, so the dimension must be a multiple of 8')
			return #[doc, new Field(VespaPackage.BITS + name, 'tensor<int8>(x[' + (dim / 8) + '])', 'TENSOR', false, false, 'hamming', hnsw, name, #[], 'binarize | pack_bits')]
		}
		val bits = if (written(q, 'bits')) q.bits else 8.0
		if (bits == 16.0) {
			return #[doc, new Field(VespaPackage.HALF + name, 'tensor<bfloat16>(x[' + dim + '])', 'TENSOR', false, false, plain.metric, hnsw, null, #[], 'half')]
		}
		if (bits != 8.0) throw Unsupported.of('scalar quantization with ' + VespaPackage.number(bits) + ' bits; Vespa tensor cells of fewer than 32 bits are bfloat16 (16) and int8 (8)')
		if (metric != 'cosine') {
			throw Unsupported.of('8-bit scalar quantization of a ' + metric + ' field; the runtime scales each vector to int8 by its largest absolute value, which keeps angles but not ' + metric + ' distances. Write bits 16, type binary or metric cosine')
		}
		#[doc, new Field(VespaPackage.BYTE + name, 'tensor<int8>(x[' + dim + '])', 'TENSOR', false, false, plain.metric, hnsw, null, #[], 'byte')]
	}

	def String metric(VectorField field, VectorIndex index) {
		val chosen = if (written(field, 'metric')) field.metric else if (index !== null && written(index, 'metric')) index.metric
			else if (field.type == EVectorDType.SPARSE_FLOAT_VECTOR) EMetric.DOT else if (field.type == EVectorDType.BINARY_VECTOR) EMetric.HAMMING else EMetric.COSINE
		chosen.literal
	}

	/** angular for cosine (prenormalized-angular for normalized vectors), euclidean, dotproduct and hamming. */
	def String distanceMetric(VectorField field, VectorIndex index) {
		val chosen = metric(field, index)
		val distance = METRICS.get(chosen)
		if (distance === null) throw Unsupported.of('the ' + chosen + ' metric; Vespa\'s distance metrics are euclidean, angular, dotproduct, prenormalized-angular, geodegrees and hamming')
		if (chosen == 'cosine' && field.normalized) VespaPackage.PRENORMALIZED else distance
	}

	/** HNSW for hnsw and auto with max-links-per-node and neighbors-to-explore-at-insert; no index (exact search) for flat or none. */
	def Hnsw hnsw(VectorIndex index) {
		hnsw(index, false)
	}

	/** The checks of a vector index; ungraphed: an index that ranks every selected record, which has no family to map. */
	def private Hnsw hnsw(VectorIndex index, boolean ungraphed) {
		if (index === null) return null
		if (written(index, 'accelerator') && index.accelerator.literal == 'gpu') throw Unsupported.of('gpu acceleration; Vespa builds and searches HNSW indexes on the CPU')
		if (index.onDisk) throw Unsupported.of(NO_DISK_SETTING)
		if (written(index, 'centroids')) throw Unsupported.of('centroids; Vespa\'s vector index is HNSW (no IVF lists)')
		for (key : ModelUtil.extParams(index, VespaGenerator.VENDOR).keySet) throw Unsupported.of('extension parameter ' + key + ' on a vector index')
		declaredNote(index, 'online')
		if (ungraphed) return null
		switch index.family {
			case FLAT: {
				if (written(index, 'maxDegree') || written(index, 'buildCandidates')) throw Unsupported.of('graph settings on a flat index; an exact search has no graph')
				null
			}
			case AUTO,
			case HNSW: new Hnsw(if (written(index, 'maxDegree')) index.maxDegree else null,
				if (written(index, 'buildCandidates')) index.buildCandidates else null)
			default: throw Unsupported.of(index.family.literal + ' indexes; Vespa indexes tensor attributes with HNSW (no IVF, Vamana or sparse inverted index)')
		}
	}

	/** Payload indexes ask for an attribute with fast-search (exact kinds) or an index field (full_text) on a declared field. */
	def void checkPayloadIndex(VectorCollection c, PayloadIndex payloadIndex) {
		val path = payloadIndex.target
		if (path.rawPath !== null) throw Unsupported.of('a payload index on a raw path; the generator indexes declared fields')
		if (!path.subFields.empty) throw Unsupported.of('a payload index on a sub-field; Vespa would carry it as a struct-field attribute, which the generated programs do not write. Index a top-level field')
		if (!(path.field instanceof PayloadField)) throw Unsupported.of('a payload index on a vector field')
		for (key : ModelUtil.extParams(payloadIndex, VespaGenerator.VENDOR).keySet) throw Unsupported.of('extension parameter ' + key + ' on a payload index')
		if (payloadIndex.onDisk) throw Unsupported.of(NO_DISK_SETTING)
		note(payloadIndex, 'structure', 'lowercase', 'minTokenLength', 'maxTokenLength', 'prefixMatch')
		val field = schema(c).field(name(c, path.field))
		val expected = switch payloadIndex.kind {
			case KEYWORD,
			case UUID,
			case DATETIME: 'STRING'
			case BOOL: 'BOOL'
			case INTEGER,
			case FLOAT: 'NUMERIC'
			case FULL_TEXT: 'TEXT'
			case GEO: throw Unsupported.of('geo payload indexes; Vespa would carry them as position fields, which the generated programs do not write. Index numeric latitude and longitude fields')
			case JSON: throw Unsupported.of('json payload indexes; Vespa would carry them as struct-field attributes, which the generated programs do not write. Index top-level fields')
		}
		if (field.kind != expected) throw Unsupported.of('a ' + payloadIndex.kind.literal + ' index on ' + field.name + ', which is a ' + field.kind + ' field; Vespa would carry it as a synthetic field with its own indexing, which the generated programs do not write. Declare the index with the kind of the field')
	}

	// ---------------------------------------------------------------- the package

	def boolean isDeployed(String documentType) {
		deployed.containsKey(documentType)
	}

	def void put(Schema schema) {
		deployed.put(schema.name, schema)
	}

	def void remove(String documentType) {
		deployed.remove(documentType)
	}

	def List<Schema> current() {
		deployed.values.toList
	}

	/** The files of the package as it stands, as code-model texts (the copy rows deploy it). */
	def Entries files() {
		val contents = entries
		for (file : VespaPackage.files(current).entrySet) contents.put(file.key, text(file.value))
		contents
	}

	/**
	 * Deploys the package as the program's statements leave it. created and dropped name the document types the statement adds or
	 * removes; the runtime checks them against the deployed application (an existing type fails a create unless skip is set, a
	 * missing type fails a drop unless ignore is set) and deletes the documents of the dropped types before the deployment.
	 */
	def Stmt deploy(List<String> overrides, List<String> created, boolean skip, List<String> dropped, boolean ignore) {
		val files = VespaPackage.files(current)
		val contents = entries
		for (file : files.entrySet) contents.put(file.key, text(file.value))
		val args = kw('files', contents)
		if (!files.empty && !overrides.empty) args.put('overrides', text(VespaPackage.validationOverrides(overrides)))
		if (!created.empty) {
			args.put('created', texts(created))
			if (skip) args.put('skip_existing', flag(true))
		}
		if (!dropped.empty) {
			args.put('dropped', texts(dropped))
			if (ignore) args.put('ignore_missing', flag(true))
		}
		new Code.Run(runtime('deploy', args))
	}

	/** Settings of a declaration that Vespa ignores, listed only on the statement that creates the collection. */
	def private void declaredNote(EObject host, String... features) {
		if (declaring) note(host, features)
	}

	def void setDeclaring(boolean value) {
		declaring = value
	}

	def void note(EObject host, String... features) {
		for (feature : features) {
			if (written(host, feature)) notes += feature + ' on ' + host.eClass.name
		}
	}

	def static Entries kw(Object... pairs) {
		val result = entries
		for (var i = 0; i < pairs.length; i += 2) {
			result.put(pairs.get(i) as String, pairs.get(i + 1) as Code.Expr)
		}
		result
	}
}
