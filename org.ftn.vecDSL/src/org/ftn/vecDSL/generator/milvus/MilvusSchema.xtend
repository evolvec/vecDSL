package org.ftn.vecDSL.generator.milvus

import java.util.LinkedHashMap
import java.util.List
import java.util.Map
import org.eclipse.emf.ecore.EObject
import org.eclipse.xtext.EcoreUtil2
import org.ftn.vecDSL.generator.code.Code
import org.ftn.vecDSL.generator.code.Code.Entries
import org.ftn.vecDSL.generator.code.Code.Expr
import org.ftn.vecDSL.generator.code.Code.Make
import org.ftn.vecDSL.generator.code.Code.Stmt
import org.ftn.vecDSL.generator.code.Literals
import org.ftn.vecDSL.generator.common.Unsupported
import org.ftn.vecDSL.util.ModelUtil
import org.ftn.vecDSL.vecDSL.Analyzer
import org.ftn.vecDSL.vecDSL.AnalyzerFilter
import org.ftn.vecDSL.vecDSL.Cluster
import org.ftn.vecDSL.vecDSL.EAccelerator
import org.ftn.vecDSL.vecDSL.EAnalyzerFilterType
import org.ftn.vecDSL.vecDSL.EConsistencyLevel
import org.ftn.vecDSL.vecDSL.EFieldLimit
import org.ftn.vecDSL.vecDSL.EFunctionType
import org.ftn.vecDSL.vecDSL.EMatchOperator
import org.ftn.vecDSL.vecDSL.EMetric
import org.ftn.vecDSL.vecDSL.EPartitionStrategy
import org.ftn.vecDSL.vecDSL.EPayloadIndexKind
import org.ftn.vecDSL.vecDSL.EQuantizationKind
import org.ftn.vecDSL.vecDSL.EScalarDType
import org.ftn.vecDSL.vecDSL.EStorageType
import org.ftn.vecDSL.vecDSL.ETextOp
import org.ftn.vecDSL.vecDSL.ETextQueryType
import org.ftn.vecDSL.vecDSL.ETokenizer
import org.ftn.vecDSL.vecDSL.EVectorDType
import org.ftn.vecDSL.vecDSL.EmbeddingModel
import org.ftn.vecDSL.vecDSL.Field
import org.ftn.vecDSL.vecDSL.Function
import org.ftn.vecDSL.vecDSL.HybridSearch
import org.ftn.vecDSL.vecDSL.KeywordLeg
import org.ftn.vecDSL.vecDSL.KeywordSearch
import org.ftn.vecDSL.vecDSL.PayloadField
import org.ftn.vecDSL.vecDSL.PayloadIndex
import org.ftn.vecDSL.vecDSL.Predicate
import org.ftn.vecDSL.vecDSL.SearchFieldRef
import org.ftn.vecDSL.vecDSL.ShardConfig
import org.ftn.vecDSL.vecDSL.StorageConfig
import org.ftn.vecDSL.vecDSL.StringLit
import org.ftn.vecDSL.vecDSL.VectorCollection
import org.ftn.vecDSL.vecDSL.VectorField
import org.ftn.vecDSL.vecDSL.VectorIndex

import static org.ftn.vecDSL.generator.code.Code.*
import static org.ftn.vecDSL.util.ModelUtil.written

/** Maps vecDSL collections, fields, functions and indexes to Milvus schema, function and index definitions. */
class MilvusSchema {

	static val COLLECTION_ARGUMENTS = #{'num_shards', 'num_partitions'}

	/** The most bytes a Milvus VARCHAR field holds. */
	static val MAX_BYTES = 65535

	/** The text operators MilvusFilter writes as TEXT_MATCH or PHRASE_MATCH (wildcard is a like expression). */
	static val MATCH_OPERATORS = #{ETextOp.MATCH, ETextOp.MATCH_ALL_TERMS, ETextOp.MATCH_ANY_TERM, ETextOp.CONTAINS_TEXT,
		ETextOp.PHRASE}

	val List<String> notes

	new(List<String> notes) {
		this.notes = notes
	}

	def List<Stmt> createCollection(VectorCollection c, boolean ifNotExists) {
		if (c.ttlField !== null) throw Unsupported.of('ttl-field is not generated for Milvus by vecDSL 2.0; leave it out, or run the program on a target that generates it')
		if (!c.crossReferences.empty) throw Unsupported.of('cross-ref; Milvus collections hold no references to other collections')
		if (c.external !== null) external(c)
		note(c, 'tags', 'deletionProtection', 'storedSourceFields', 'embeddingModel', 'generativeModel', 'limits')
		val List<Stmt> statements = newArrayList
		statements += new Code.Run(client('create_collection', collectionArgs(c)))
		if (c.external !== null) {
			statements += new Code.Run(runtime('refresh_external', kw('collection_name', text(c.name), 'wait', flag(true))))
		}
		for (partition : manualPartitions(c)) {
			statements += new Code.Run(client('create_partition', kw('collection_name', text(c.name), 'partition_name', text(partition))))
		}
		for (alias : c.aliases) {
			statements += new Code.Run(client('create_alias', kw('collection_name', text(c.name), 'alias', text(alias.name))))
		}
		if (!ifNotExists) return statements
		newArrayList(new Code.When(runtime('has_collection', kw('collection_name', text(c.name))), true, statements) as Stmt)
	}

	def Make schema(VectorCollection c) {
		val args = entries
		if (c.autoId) args.put('auto_id', flag(true))
		if (c.dynamic) args.put('enable_dynamic_field', flag(true))
		if (c.description !== null) args.put('description', text(c.description))
		if (c.external !== null) {
			args.put('external_source', text(c.external.location))
			args.put('external_spec', runtime('external_spec', kw('source', text(c.external.location), 'format', text(externalFormat(c)))))
		}
		args.put('fields', items(c.fields.map[make('Field', fieldArgs(c, it))]))
		val functions = functions(c)
		if (!functions.empty) args.put('functions', items(functions))
		make('Schema', args)
	}

	def Entries fieldArgs(VectorCollection c, Field field) {
		val args = kw('field_name', text(ModelUtil.fieldName(field)))
		switch field {
			VectorField: vectorFieldArgs(field, args)
			PayloadField: payloadFieldArgs(c, field, args)
		}
		args.entries.putAll(extValues(field))
		// MAPPING.md note 15: a source-backed field names its column; the declared key is such a field, Milvus keys the
		// records by its virtual primary key, and a function output (BM25) is computed by Milvus, not read
		if (c.external !== null) {
			args.entries.remove('is_primary')
			if (!functionOutput(c, field)) args.put('external_field', text(ModelUtil.fieldName(field)))
		}
		args
	}

	/** Milvus external collections read these schemes (pkg/util/externalspec allowedExternalSourceSchemes, v3.0.4). */
	public static val EXTERNAL_SCHEMES = #['s3', 's3a', 'aws', 'minio', 'oss', 'cos', 'obs', 'gs', 'gcs', 'azure']

	/**
	 * A collection derived from an external source (MAPPING.md note 15): Milvus 3.0.4 serves it read-only from the files at
	 * the location, refreshed on request; the validation of NormalizeAndValidateExternalCollectionSchema decides what the
	 * schema may declare.
	 */
	def private void external(VectorCollection c) {
		val location = c.external.location
		val scheme = if (location.contains('://')) location.substring(0, location.indexOf('://')).toLowerCase else ''
		if (!EXTERNAL_SCHEMES.contains(scheme)) {
			throw Unsupported.of('a collection derived from ' + location + '; Milvus external collections read object storage URIs (' + EXTERNAL_SCHEMES.map[it + '://'].join(', ') + ')')
		}
		val why = '; Milvus external collections are read from the source files (external table schema validation, v3.0.4)'
		if (c.autoId) throw Unsupported.of('auto-id on a collection derived from an external source' + why + ', keys come from the source')
		if (c.dynamic) throw Unsupported.of('a dynamic collection derived from an external source' + why + ' and declare every field')
		if (ModelUtil.partitionKey(c) !== null || c.fields.filter(PayloadField).exists[partitionKey]) {
			throw Unsupported.of('a partition key on a collection derived from an external source' + why + ' and take no partition key')
		}
		if (c.fields.filter(PayloadField).exists[structArray(it)]) {
			throw Unsupported.of('an array of structs on a collection derived from an external source' + why + ' and take no struct array fields')
		}
		val key = scalarType((c.primaryKey as PayloadField).type)
		if (key != 'INT64' && key != 'VARCHAR') throw Unsupported.of('primary key of type ' + (c.primaryKey as PayloadField).type.literal)
	}

	/** The Milvus external_spec format of a derived-from clause; parquet when unwritten (specutil.ParseExternalSpec). */
	def static String externalFormat(VectorCollection c) {
		if (!written(c.external, 'format')) return 'parquet'
		switch c.external.format.literal {
			case 'lance': 'lance-table'
			case 'iceberg': 'iceberg-table'
			default: c.external.format.literal
		}
	}

	/** A field that a collection function (BM25) writes: Milvus computes it, so it maps no external column. */
	def private boolean functionOutput(VectorCollection c, Field field) {
		c.functions.exists[outputs.contains(field)]
	}

	def private void vectorFieldArgs(VectorField field, Entries args) {
		if (field.multiVector) throw Unsupported.of('multi-vector fields')
		args.put('datatype', dataType(vectorType(field.type)))
		if (field.type != EVectorDType.SPARSE_FLOAT_VECTOR) {
			if (field.dimension <= 0) throw Unsupported.of('vector field ' + ModelUtil.fieldName(field) + ' without dim')
			args.put('dim', num(field.dimension))
		}
		if (field.nullable) args.put('nullable', flag(true))
		if (field.description !== null) args.put('description', text(field.description))
		note(field, 'onDisk', 'limits')
	}

	def private void payloadFieldArgs(VectorCollection c, PayloadField field, Entries args) {
		val type = scalarType(field.type)
		args.put('datatype', dataType(type))
		if (field === c.primaryKey) {
			if (type != 'INT64' && type != 'VARCHAR') throw Unsupported.of('primary key of type ' + field.type.literal)
			args.put('is_primary', flag(true))
		}
		if (type == 'VARCHAR') args.put('max_length', num(maxLength(field)))
		if (type == 'ARRAY' && written(field, 'elementType') && field.elementType == EScalarDType.STRUCT) {
			structArray(field, args)
		} else if (type == 'ARRAY') {
			if (!written(field, 'elementType')) throw Unsupported.of('array field ' + field.name + ' without element-type')
			val element = scalarType(field.elementType)
			if (#['ARRAY', 'JSON', 'GEOMETRY'].contains(element)) throw Unsupported.of('arrays of ' + field.elementType.literal)
			args.put('element_type', dataType(element))
			args.put('max_capacity', num(limit(field, EFieldLimit.ARRAY_LEN, 4096)))
			if (element == 'VARCHAR') args.put('max_length', num(maxLength(field)))
		}
		if (!field.subFields.empty && type != 'JSON' && !structArray(field)) throw Unsupported.of('sub-fields on ' + field.type.literal + ' fields')
		if (field.nullable) args.put('nullable', flag(true))
		if (field.defaultValue !== null) args.put('default_value', MilvusNumbers.of(field.defaultValue))
		if (field.partitionKey || ModelUtil.partitionKey(c) === field) args.put('is_partition_key', flag(true))
		val bm25Input = c.functions.exists[it.type == EFunctionType.BM25 && inputs.contains(field)]
		val matched = field.fullText || (type == 'VARCHAR' && textMatched(c, field))
		if (matched || field.analyzer !== null || bm25Input) {
			args.put('enable_analyzer', flag(true))
			if (field.analyzer !== null) args.put('analyzer_params', analyzerParams(field.analyzer))
		}
		if (matched) args.put('enable_match', flag(true))
		if (field.description !== null) args.put('description', text(field.description))
		if (structArray(field)) note(field, 'documentBody') else note(field, 'nested', 'documentBody')
	}

	/** An array of structs with declared sub-fields: a Milvus struct array field (MAPPING.md note 14). */
	def static boolean structArray(PayloadField field) {
		field.type == EScalarDType.ARRAY && field.elementType == EScalarDType.STRUCT && !field.subFields.empty
	}

	/**
	 * A Milvus struct array field (MAPPING.md note 14): element type STRUCT, the capacity of the array, and one scalar
	 * sub-field per declared sub-field. Milvus keeps scalar sub-fields as arrays and refuses nested arrays, JSON, primary
	 * keys, defaults and per-sub-field nullability (proxy validateFieldType, pymilvus StructFieldSchema).
	 */
	def private void structArray(PayloadField field, Entries args) {
		if (field.subFields.empty) throw Unsupported.of('an array of structs without sub-fields; a Milvus struct array field declares its sub-fields')
		args.put('element_type', dataType('STRUCT'))
		args.put('max_capacity', num(limit(field, EFieldLimit.ARRAY_LEN, 4096)))
		val List<Expr> members = newArrayList
		for (member : field.subFields) {
			if (!(member instanceof PayloadField)) throw Unsupported.of('vector sub-fields in an array of structs')
			val sub = member as PayloadField
			val subType = scalarType(sub.type)
			if (!#['INT64', 'INT8', 'FLOAT', 'DOUBLE', 'BOOL', 'VARCHAR'].contains(subType)) {
				throw Unsupported.of('a ' + sub.type.literal + ' sub-field in an array of structs; Milvus struct sub-fields are scalar (bool, integer, float, double, varchar)')
			}
			if (sub.nullable || sub.defaultValue !== null) throw Unsupported.of('nullable or default sub-fields in an array of structs')
			val subArgs = kw('field_name', text(ModelUtil.fieldName(sub)), 'datatype', dataType(subType))
			if (subType == 'VARCHAR') subArgs.put('max_length', num(maxLength(sub)))
			members += make('Field', subArgs)
		}
		args.put('struct_fields', items(members))
	}

	/**
	 * Whether a statement of the program matches terms or phrases in the field: a filter predicate with a match operator
	 * on it (TEXT_MATCH, PHRASE_MATCH), or a keyword search or leg whose phrase or 'operator and' clause adds TEXT_MATCH or
	 * PHRASE_MATCH on it (MilvusStatements, KeywordSearch). A Milvus server evaluates both only on a VARCHAR field created
	 * with enable_analyzer and enable_match ("field ... does not enable match"); Milvus Lite does not check it. So a field
	 * that is matched gets both even when it is not declared full-text, for example a document-body field filtered with
	 * contains_text (chroma_demo).
	 */
	def boolean textMatched(VectorCollection c, PayloadField field) {
		val root = EcoreUtil2.getRootContainer(c)
		EcoreUtil2.getAllContentsOfType(root, Predicate).exists [ predicate |
			predicate.text !== null && MATCH_OPERATORS.contains(predicate.textOp) && predicate.target !== null
				&& predicate.target.rawPath === null && predicate.target.subFields.empty && predicate.target.field === field
		] || EcoreUtil2.getAllContentsOfType(root, KeywordSearch).exists [ search |
			search.collection === c && termsOrPhrases(search) && matches(c, search.searchFields, field)
		] || EcoreUtil2.getAllContentsOfType(root, KeywordLeg).exists [ leg |
			EcoreUtil2.getContainerOfType(leg, HybridSearch).collection === c && termsOrPhrases(leg) && matches(c, leg.searchFields, field)
		] || highlightedIn(root, c, field)
	}

	/**
	 * Whether a keyword or hybrid search of the program highlights the field: the Milvus lexical highlighter analyzes it with
	 * the field's analyzer and marks the query terms that TEXT_MATCH would match (MAPPING.md note 12), so the field gets
	 * enable_analyzer and enable_match.
	 */
	def private boolean highlightedIn(EObject root, VectorCollection c, PayloadField field) {
		EcoreUtil2.getAllContentsOfType(root, KeywordSearch).exists[collection === c && highlighted.contains(field)]
			|| EcoreUtil2.getAllContentsOfType(root, HybridSearch).exists[collection === c && highlighted.contains(field)]
	}

	/** Whether a keyword search or leg matches in the field: its first named field, else the input of the collection's BM25 function. */
	def private boolean matches(VectorCollection c, List<SearchFieldRef> refs, PayloadField field) {
		if (!refs.empty) return refs.head.field === field
		c.functions.exists[f | f.type == EFunctionType.BM25 && !f.inputs.empty && f.inputs.head === field]
	}

	/** Whether the text-query or operator clause of a KeywordSearch or KeywordLeg adds PHRASE_MATCH or TEXT_MATCH. */
	def private boolean termsOrPhrases(EObject search) {
		val type = search.eGet(search.eClass.getEStructuralFeature('textQueryType'))
		type == ETextQueryType.PHRASE || type == ETextQueryType.PHRASE_PREFIX || written(search, 'matchOperator')
			&& search.eGet(search.eClass.getEStructuralFeature('matchOperator')) == EMatchOperator.AND
	}

	/**
	 * The size of the column in bytes: Milvus counts max_length in UTF-8 bytes, and max-length counts characters, so the column
	 * takes four bytes for each and the runtime checks the characters before a write (MAPPING.md note 21). max_size counts bytes.
	 */
	def private int maxLength(PayloadField field) {
		if (written(field, 'maxLength')) {
			val bytes = Math.min(field.maxLength * 4L, MAX_BYTES) as int
			return Math.min(bytes, limit(field, EFieldLimit.MAX_SIZE, MAX_BYTES))
		}
		if (field.type == EScalarDType.UUID) return 36
		limit(field, EFieldLimit.MAX_SIZE, MAX_BYTES)
	}

	/** The declared max-length of the collection's fields, in characters, as the runtime checks it before a write; null without one. The
	 * entry of an array of structs holds those of its sub-fields. */
	def static Entries lengths(VectorCollection c) {
		lengths(ModelUtil.payloadFields(c))
	}

	def private static Entries lengths(Iterable<PayloadField> fields) {
		val result = entries
		for (field : fields) {
			if (written(field, 'maxLength')) result.put(ModelUtil.fieldName(field), num(field.maxLength))
			if (structArray(field)) {
				val members = lengths(field.subFields.filter(PayloadField))
				if (members !== null) result.put(ModelUtil.fieldName(field), members)
			}
		}
		if (result.entries.empty) null else result
	}

	def private int limit(PayloadField field, EFieldLimit kind, int fallback) {
		val declared = field.limits.findFirst[type == kind]
		if (declared === null) fallback else declared.value
	}

	def String scalarType(EScalarDType type) {
		switch type {
			case INT: 'INT64'
			case BIGINT: 'INT64'
			case INT8: 'INT8'
			case FLOAT: 'FLOAT'
			case DOUBLE: 'DOUBLE'
			case BOOL: 'BOOL'
			case VARCHAR: 'VARCHAR'
			case TEXT: 'VARCHAR'
			case UUID: 'VARCHAR'
			case DATE: 'TIMESTAMPTZ'
			case DATETIME: 'TIMESTAMPTZ'
			case TIMESTAMPTZ: 'TIMESTAMPTZ'
			case JSON: 'JSON'
			case MAP: 'JSON'
			case STRUCT: 'JSON'
			case ARRAY: 'ARRAY'
			case GEO_POINT: 'GEOMETRY'
			case GEOMETRY: 'GEOMETRY'
			default: throw Unsupported.of(type.literal + ' fields')
		}
	}

	def String vectorType(EVectorDType type) {
		switch type {
			case FLOAT_VECTOR: 'FLOAT_VECTOR'
			case FLOAT16_VECTOR: 'FLOAT16_VECTOR'
			case BFLOAT16_VECTOR: 'BFLOAT16_VECTOR'
			case INT8_VECTOR: 'INT8_VECTOR'
			case BINARY_VECTOR: 'BINARY_VECTOR'
			case SPARSE_FLOAT_VECTOR: 'SPARSE_FLOAT_VECTOR'
			default: throw Unsupported.of(type.literal + ' fields')
		}
	}

	def private Expr dataType(String name) {
		new Code.Sym('DataType', name)
	}

	def List<Make> functions(VectorCollection c) {
		val List<Make> result = newArrayList
		result += c.functions.map[function(it)]
		for (field : ModelUtil.vectorFields(c).filter[model !== null && !sourceFields.empty]) {
			if (ModelUtil.producingFunction(c, field) === null) {
				if (field.sourceFields.size > 1) throw Unsupported.of('embedding a vector field from several fields')
				result += embedding(ModelUtil.fieldName(field) + '_embedding', field.sourceFields, #[field], field.model, field)
			}
		}
		result
	}

	def Make function(Function function) {
		switch function.type {
			case BM25: make('Function', kw(
				'name', text(function.name),
				'function_type', new Code.Sym('FunctionType', 'BM25'),
				'input_field_names', texts(function.inputs.map[ModelUtil.fieldName(it)]),
				'output_field_names', texts(function.outputs.map[ModelUtil.fieldName(it)])
			))
			case TEXT_EMBEDDING: embedding(function.name, function.inputs, function.outputs, function.model, function)
			default: throw Unsupported.of(function.type.literal + ' functions')
		}
	}

	def private Make embedding(String name, List<Field> inputs, List<? extends Field> outputs, EmbeddingModel model, EObject host) {
		if (model === null || model.provider === null || model.modelId === null) {
			throw Unsupported.of('text embedding without an embedding model with provider and model-id')
		}
		val params = kw('provider', text(model.provider), 'model_name', text(model.modelId))
		params.entries.putAll(extValues(model))
		params.entries.putAll(extValues(host))
		make('Function', kw(
			'name', text(name),
			'function_type', new Code.Sym('FunctionType', 'TEXTEMBEDDING'),
			'input_field_names', texts(inputs.map[ModelUtil.fieldName(it)]),
			'output_field_names', texts(outputs.map[ModelUtil.fieldName(it)]),
			'params', params
		))
	}

	def Entries analyzerParams(Analyzer analyzer) {
		val result = entries
		if (analyzer.tokenizer == ETokenizer.LANGUAGE) {
			result.put('type', text(language(analyzer.language)))
		} else {
			result.put('tokenizer', text(tokenizer(analyzer.tokenizer)))
		}
		val List<Expr> filters = newArrayList
		filters += analyzer.filters.map[filter(it, analyzer)]
		if (analyzer.stopwords !== null && !analyzer.filters.exists[type == EAnalyzerFilterType.STOP]) {
			filters += stopFilter(analyzer)
		}
		if (!filters.empty) result.put('filter', items(filters))
		result.entries.putAll(extValues(analyzer))
		result
	}

	def private String tokenizer(ETokenizer tokenizer) {
		switch tokenizer {
			case STANDARD: 'standard'
			case WHITESPACE: 'whitespace'
			case ICU: 'icu'
			default: throw Unsupported.of(tokenizer.literal + ' tokenizer')
		}
	}

	def private String language(String language) {
		switch (language ?: 'english').toLowerCase {
			case 'en': 'english'
			case 'english': 'english'
			case 'zh': 'chinese'
			case 'chinese': 'chinese'
			default: throw Unsupported.of('language analyzer ' + language)
		}
	}

	def private Expr filter(AnalyzerFilter filter, Analyzer analyzer) {
		switch filter.type {
			case LOWERCASE: text('lowercase')
			case ASCII_FOLDING: text('asciifolding')
			case STOP: stopFilter(analyzer)
			case STEMMER: kw('type', text('stemmer'), 'language', text(language(analyzer.language)))
			default: throw Unsupported.of(filter.type.literal + ' token filter')
		}
	}

	def private Expr stopFilter(Analyzer analyzer) {
		val words = analyzer.stopwords ?: 'english'
		kw('type', text('stop'), 'stop_words', texts(#[if (words.startsWith('_')) words else '_' + words + '_']))
	}

	def Make vectorIndex(VectorCollection c, VectorField field, VectorIndex index) {
		val type = indexType(field, index)
		val args = kw('field_name', text(ModelUtil.fieldName(field)))
		if (index !== null) args.put('index_name', text(index.name))
		args.put('index_type', text(type))
		args.put('metric_type', text(metric(c, field, index)))
		val params = indexParams(c, field, index, type)
		if (!params.empty) args.put('params', entries(params))
		make('Index', args)
	}

	def String indexType(VectorField field, VectorIndex index) {
		val override = extString(index, 'index_type')
		if (override !== null) return override
		if (index === null) {
			return if (field.type == EVectorDType.SPARSE_FLOAT_VECTOR) 'SPARSE_INVERTED_INDEX' else 'AUTOINDEX'
		}
		val quantization = if (index.quantization === null) EQuantizationKind.NONE else index.quantization.type
		val gpu = index.accelerator == EAccelerator.GPU
		val binary = field.type == EVectorDType.BINARY_VECTOR
		switch index.family {
			case AUTO: 'AUTOINDEX'
			case FLAT: if (gpu) 'GPU_BRUTE_FORCE' else if (binary) 'BIN_FLAT' else 'FLAT'
			case HNSW: if (gpu) 'GPU_CAGRA' else hnsw(quantization)
			case IVF: if (binary) 'BIN_IVF_FLAT' else ivf(quantization, gpu, index)
			case VAMANA: if (gpu) throw Unsupported.of('vamana on GPU') else 'DISKANN'
			case SPARSE_INVERTED: 'SPARSE_INVERTED_INDEX'
		}
	}

	def private String hnsw(EQuantizationKind quantization) {
		switch quantization {
			case NONE: 'HNSW'
			case SCALAR: 'HNSW_SQ'
			case PRODUCT: 'HNSW_PQ'
			default: throw Unsupported.of(quantization.literal + ' quantization on HNSW')
		}
	}

	def private String ivf(EQuantizationKind quantization, boolean gpu, VectorIndex index) {
		switch quantization {
			case NONE: if (gpu) 'GPU_IVF_FLAT' else 'IVF_FLAT'
			case PRODUCT: if (gpu) 'GPU_IVF_PQ' else 'IVF_PQ'
			case SCALAR: {
				if (gpu || (written(index.quantization, 'bits') && index.quantization.bits != 8)) {
					throw Unsupported.of('scalar quantization other than 8-bit on IVF')
				}
				'IVF_SQ8'
			}
			default: throw Unsupported.of(quantization.literal + ' quantization on IVF')
		}
	}

	def String metric(VectorCollection c, VectorField field, VectorIndex index) {
		val function = ModelUtil.producingFunction(c, field)
		if (function !== null && function.type == EFunctionType.BM25) return 'BM25'
		val metric = if (written(field, 'metric')) field.metric
			else if (index !== null && written(index, 'metric')) index.metric
			else if (field.type == EVectorDType.SPARSE_FLOAT_VECTOR) EMetric.DOT
			else if (field.type == EVectorDType.BINARY_VECTOR) EMetric.HAMMING
			else EMetric.COSINE
		metricName(metric)
	}

	def String metricName(EMetric metric) {
		switch metric {
			case COSINE: 'COSINE'
			case EUCLIDEAN: 'L2'
			case DOT: 'IP'
			case HAMMING: 'HAMMING'
			case JACCARD: 'JACCARD'
			default: throw Unsupported.of(metric.literal + ' metric')
		}
	}

	def private Map<String, Expr> indexParams(VectorCollection c, VectorField field, VectorIndex index, String type) {
		val params = new LinkedHashMap<String, Expr>
		if (index !== null) {
			if (type.startsWith('HNSW')) {
				if (written(index, 'maxDegree')) params.put('M', num(index.maxDegree))
				if (written(index, 'buildCandidates')) params.put('efConstruction', num(index.buildCandidates))
			}
			if (type.contains('IVF') && written(index, 'centroids')) params.put('nlist', num(index.centroids))
			val quantization = index.quantization
			if (quantization !== null) {
				if (type == 'HNSW_SQ') params.put('sq_type', text(sqType(quantization.bits, written(quantization, 'bits'))))
				if (type.endsWith('_PQ') && written(quantization, 'subvectors')) params.put('m', num(quantization.subvectors))
				note(quantization, 'rescore', 'oversampling', 'keepOriginals', 'truncateDimension')
				params.putAll(extValues(quantization))
			}
			note(index, 'onDisk', 'online', 'searchCandidates')
			params.putAll(extValues(index).filter[key, value|key != 'index_type'])
		}
		val function = ModelUtil.producingFunction(c, field)
		if (function !== null && function.type == EFunctionType.BM25) {
			val analyzer = function.analyzer ?: function.inputs.filter(PayloadField).map[it.analyzer].filterNull.head
			if (analyzer !== null && written(analyzer, 'bm25K1')) params.put('bm25_k1', num(analyzer.bm25K1))
			if (analyzer !== null && written(analyzer, 'bm25B')) params.put('bm25_b', num(analyzer.bm25B))
		}
		params
	}

	def private String sqType(double bits, boolean given) {
		if (!given) return 'SQ8'
		switch bits as int {
			case 8: 'SQ8'
			case 6: 'SQ6'
			case 4: 'SQ4'
			case 16: 'FP16'
			default: throw Unsupported.of(bits + '-bit scalar quantization')
		}
	}

	def Make payloadIndex(PayloadIndex index) {
		if (index.kind == EPayloadIndexKind.FULL_TEXT) {
			notes += 'full_text payload index ' + index.name + ' (declare the field full-text)'
			return null
		}
		val target = index.target
		val root = if (target.rawPath !== null) target.rawPath.split('\\.').head else ModelUtil.fieldName(target.field)
		val args = kw('field_name', text(root), 'index_name', text(index.name))
		args.put('index_type', text(extString(index, 'index_type') ?: payloadIndexType(index)))
		val params = new LinkedHashMap<String, Expr>
		if (target.rawPath !== null || !target.subFields.empty) {
			params.put('json_path', text(MilvusFilter.path(target)))
			params.put('json_cast_type', text(castType(index)))
		}
		params.putAll(extValues(index).filter[key, value|key != 'index_type'])
		if (!params.empty) args.put('params', entries(params))
		note(index, 'analyzer', 'onDisk', 'lowercase', 'prefixMatch', 'minTokenLength', 'maxTokenLength')
		make('Index', args)
	}

	def private String payloadIndexType(PayloadIndex index) {
		if (written(index, 'structure')) {
			return switch index.structure {
				case INVERTED: 'INVERTED'
				case BITMAP: 'BITMAP'
				case BTREE: 'STL_SORT'
				default: 'AUTOINDEX'
			}
		}
		switch index.kind {
			case GEO: 'RTREE'
			case JSON: 'INVERTED'
			case KEYWORD: 'INVERTED'
			default: 'AUTOINDEX'
		}
	}

	def private String castType(PayloadIndex index) {
		if (!written(index, 'castType')) return 'varchar'
		switch index.castType {
			case BOOL: 'bool'
			case VARCHAR: 'varchar'
			case TEXT: 'varchar'
			case INT: 'double'
			case BIGINT: 'double'
			case INT8: 'double'
			case FLOAT: 'double'
			case DOUBLE: 'double'
			default: throw Unsupported.of('JSON index cast to ' + index.castType.literal)
		}
	}

	def List<Make> indexes(VectorCollection c) {
		val List<Make> result = newArrayList
		result += ModelUtil.vectorFields(c).map[vectorIndex(c, it, ModelUtil.vectorIndex(c, it))]
		result += c.indexes.filter(PayloadIndex).map[payloadIndex(it)].filterNull
		result
	}

	def Entries collectionArgs(VectorCollection c) {
		val args = kw('collection_name', text(c.name), 'schema', schema(c), 'index_params', items(indexes(c)))
		// N1: an unwritten level is target-defined. Milvus's own default (Bounded) lets a read miss the program's own
		// writes for up to a few seconds on a server, which breaks 'wait' (SPEC WriteOptions: durable and visible before
		// the statement ends) for every later read. The generated collection is Strong unless the program says otherwise
		// (DECISIONS.md 27); Milvus Lite reads its own writes either way.
		args.put('consistency_level', consistency(if (written(c, 'consistency')) c.consistency else EConsistencyLevel.STRONG))
		val sharding = (EcoreUtil2.getContainerOfType(c, Cluster) ?: c.cluster)?.sharding
		if (sharding !== null) args.put('num_shards', shards(sharding))
		val properties = new LinkedHashMap<String, Expr>
		if (written(c, 'ttlSeconds')) properties.put('collection.ttl.seconds', text(String.valueOf(c.ttlSeconds)))
		if (c.storage !== null) properties.put('mmap.enabled', text(String.valueOf(mmapped(c.storage))))
		for (entry : extValues(c).entrySet) {
			if (COLLECTION_ARGUMENTS.contains(entry.key)) args.put(entry.key, entry.value) else properties.put(entry.key, entry.value)
		}
		if (!properties.empty) args.put('properties', entries(properties))
		args
	}

	/** The shards of every collection of a cluster; Milvus distributes the records over them by the hash of the primary key. */
	def private Expr shards(ShardConfig sharding) {
		if (sharding.key !== null || written(sharding, 'strategy') && sharding.strategy != EPartitionStrategy.HASH) {
			throw Unsupported.of('sharding by key or with the ' + sharding.strategy.literal + ' strategy; Milvus distributes records over the shards of a collection by the hash of the primary key')
		}
		num(sharding.shards)
	}

	/**
	 * A collection's storage clause as the collection property mmap.enabled (pkg/common/common.go MmapEnabledKey, MAPPING.md
	 * note 9): memory keeps the data in memory (false), disk maps it from local disk (true); the other storage types,
	 * locations and tiered storage are set for the whole server.
	 */
	def private boolean mmapped(StorageConfig storage) {
		if (storage.tiered) throw Unsupported.of('tiered storage; Milvus sets tiered storage for the whole server (queryNode.segcore.tieredStorage in milvus.yaml)')
		if (storage.location !== null) throw Unsupported.of('a storage location; Milvus keeps every collection in the object storage bucket of the server')
		if (storage.type == EStorageType.MEMORY) {
			if (storage.mmap) throw Unsupported.of('memory storage with mmap; Milvus maps a collection from local disk or keeps it in memory')
			return false
		}
		if (storage.type == EStorageType.DISK) return true
		throw Unsupported.of(storage.type.literal + ' storage; Milvus keeps a loaded collection in memory or maps it from local disk (mmap)')
	}

	def Expr consistency(EConsistencyLevel level) {
		new Code.Sym('ConsistencyLevel', switch level {
			case STRONG: 'Strong'
			case BOUNDED: 'Bounded'
			case SESSION: 'Session'
			case EVENTUAL: 'Eventually'
		})
	}

	def List<String> manualPartitions(VectorCollection c) {
		val key = ModelUtil.partitionKey(c)
		val List<String> names = newArrayList
		for (partition : ModelUtil.partitions(c).filter[!isIsDefault && it !== c.defaultPartition && it.key === null]) {
			if (key !== null) throw Unsupported.of('manual partitions together with a partition key')
			names += partition.name
		}
		if (key === null) {
			names += c.tenants.map[name]
			names += c.namespaces.map[it.key]
		}
		names
	}

	def Map<String, Expr> extValues(EObject host) {
		val values = new LinkedHashMap<String, Expr>
		if (host !== null) {
			for (entry : ModelUtil.extParams(host, MilvusGenerator.VENDOR).entrySet) {
				values.put(entry.key, Literals.of(entry.value))
			}
		}
		values
	}

	def String extString(EObject host, String key) {
		if (host === null) return null
		val value = ModelUtil.extParams(host, MilvusGenerator.VENDOR).get(key)
		if (value instanceof StringLit) value.value else null
	}

	def void note(EObject host, String... features) {
		for (feature : features) {
			if (written(host, feature)) notes += feature + ' on ' + host.eClass.name
		}
	}

	def static Entries kw(Object... pairs) {
		val result = entries
		for (var i = 0; i < pairs.length; i += 2) {
			result.put(pairs.get(i) as String, pairs.get(i + 1) as Expr)
		}
		result
	}
}
