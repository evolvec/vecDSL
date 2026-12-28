package org.ftn.vecDSL.generator.milvus

import java.math.BigDecimal
import java.util.LinkedHashMap
import java.util.List
import java.util.Map
import org.eclipse.emf.ecore.EObject
import org.eclipse.xtext.EcoreUtil2
import org.ftn.vecDSL.generator.Concealments
import org.ftn.vecDSL.generator.Refusals
import org.ftn.vecDSL.generator.code.Code
import org.ftn.vecDSL.generator.code.Code.Entries
import org.ftn.vecDSL.generator.code.Code.Expr
import org.ftn.vecDSL.generator.code.Code.Make
import org.ftn.vecDSL.generator.code.Code.Stmt
import org.ftn.vecDSL.generator.code.Literals
import org.ftn.vecDSL.generator.code.Program
import org.ftn.vecDSL.generator.common.Admission
import org.ftn.vecDSL.generator.common.Py
import org.ftn.vecDSL.generator.common.GroupWindow
import org.ftn.vecDSL.generator.common.ShapeSpec
import org.ftn.vecDSL.generator.common.Unsupported
import org.ftn.vecDSL.util.ModelUtil
import org.ftn.vecDSL.vecDSL.AddAliasOp
import org.ftn.vecDSL.vecDSL.AddFieldOp
import org.ftn.vecDSL.vecDSL.AddFunctionOp
import org.ftn.vecDSL.vecDSL.Alias
import org.ftn.vecDSL.vecDSL.Alter
import org.ftn.vecDSL.vecDSL.AlterOperation
import org.ftn.vecDSL.vecDSL.Analyzer
import org.ftn.vecDSL.vecDSL.AnalyzerFilter
import org.ftn.vecDSL.vecDSL.AuthConfig
import org.ftn.vecDSL.vecDSL.AwaitIndex
import org.ftn.vecDSL.vecDSL.BackupSchedule
import org.ftn.vecDSL.vecDSL.BatchQuery
import org.ftn.vecDSL.vecDSL.BoostBlock
import org.ftn.vecDSL.vecDSL.BulkImport
import org.ftn.vecDSL.vecDSL.Clone
import org.ftn.vecDSL.vecDSL.Cluster
import org.ftn.vecDSL.vecDSL.ClusterLimit
import org.ftn.vecDSL.vecDSL.CollectionLimit
import org.ftn.vecDSL.vecDSL.Compact
import org.ftn.vecDSL.vecDSL.Concept
import org.ftn.vecDSL.vecDSL.Connection
import org.ftn.vecDSL.vecDSL.Count
import org.ftn.vecDSL.vecDSL.Create
import org.ftn.vecDSL.vecDSL.Database
import org.ftn.vecDSL.vecDSL.Delete
import org.ftn.vecDSL.vecDSL.Describe
import org.ftn.vecDSL.vecDSL.DistanceMatrix
import org.ftn.vecDSL.vecDSL.Drop
import org.ftn.vecDSL.vecDSL.DropFieldOp
import org.ftn.vecDSL.vecDSL.DropFunctionOp
import org.ftn.vecDSL.vecDSL.DropSnapshot
import org.ftn.vecDSL.vecDSL.EAuthType
import org.ftn.vecDSL.vecDSL.EBoostKind
import org.ftn.vecDSL.vecDSL.ECloneMode
import org.ftn.vecDSL.vecDSL.ECollectionProperty
import org.ftn.vecDSL.vecDSL.EConflictPolicy
import org.ftn.vecDSL.vecDSL.EConsistencyLevel
import org.ftn.vecDSL.vecDSL.EFunctionType
import org.ftn.vecDSL.vecDSL.EFusionType
import org.ftn.vecDSL.vecDSL.EImportFormat
import org.ftn.vecDSL.vecDSL.EListKind
import org.ftn.vecDSL.vecDSL.EMatchOperator
import org.ftn.vecDSL.vecDSL.EPayloadIndexKind
import org.ftn.vecDSL.vecDSL.EQueryInputMode
import org.ftn.vecDSL.vecDSL.ESampleMethod
import org.ftn.vecDSL.vecDSL.EScoreForm
import org.ftn.vecDSL.vecDSL.ESnapshotScope
import org.ftn.vecDSL.vecDSL.ETextQueryType
import org.ftn.vecDSL.vecDSL.EmbeddingMigration
import org.ftn.vecDSL.vecDSL.EmbeddingModel
import org.ftn.vecDSL.vecDSL.Field
import org.ftn.vecDSL.vecDSL.FieldLimit
import org.ftn.vecDSL.vecDSL.FieldPath
import org.ftn.vecDSL.vecDSL.FileResource
import org.ftn.vecDSL.vecDSL.FileSource
import org.ftn.vecDSL.vecDSL.FilterBlock
import org.ftn.vecDSL.vecDSL.Flush
import org.ftn.vecDSL.vecDSL.Function
import org.ftn.vecDSL.vecDSL.GenerativeModel
import org.ftn.vecDSL.vecDSL.GenerativeSearch
import org.ftn.vecDSL.vecDSL.GetById
import org.ftn.vecDSL.vecDSL.HybridSearch
import org.ftn.vecDSL.vecDSL.Index
import org.ftn.vecDSL.vecDSL.InlineRecords
import org.ftn.vecDSL.vecDSL.Insert
import org.ftn.vecDSL.vecDSL.KeywordLeg
import org.ftn.vecDSL.vecDSL.KeywordSearch
import org.ftn.vecDSL.vecDSL.ListLit
import org.ftn.vecDSL.vecDSL.ListObjects
import org.ftn.vecDSL.vecDSL.Literal
import org.ftn.vecDSL.vecDSL.Load
import org.ftn.vecDSL.vecDSL.Method
import org.ftn.vecDSL.vecDSL.MetricsConfig
import org.ftn.vecDSL.vecDSL.Namespace
import org.ftn.vecDSL.vecDSL.NumberLit
import org.ftn.vecDSL.vecDSL.OutputSpec
import org.ftn.vecDSL.vecDSL.ParamSource
import org.ftn.vecDSL.vecDSL.Partition
import org.ftn.vecDSL.vecDSL.PayloadField
import org.ftn.vecDSL.vecDSL.PayloadIndex
import org.ftn.vecDSL.vecDSL.QueryMethod
import org.ftn.vecDSL.vecDSL.Quantization
import org.ftn.vecDSL.vecDSL.QueryInput
import org.ftn.vecDSL.vecDSL.RebuildIndex
import org.ftn.vecDSL.vecDSL.RecommendSearch
import org.ftn.vecDSL.vecDSL.RecordLiteral
import org.ftn.vecDSL.vecDSL.RecordSource
import org.ftn.vecDSL.vecDSL.RefreshExternal
import org.ftn.vecDSL.vecDSL.Release
import org.ftn.vecDSL.vecDSL.RenameFieldOp
import org.ftn.vecDSL.vecDSL.ReplicationConfig
import org.ftn.vecDSL.vecDSL.Reranker
import org.ftn.vecDSL.vecDSL.Restore
import org.ftn.vecDSL.vecDSL.RoleBinding
import org.ftn.vecDSL.vecDSL.Sample
import org.ftn.vecDSL.vecDSL.ScoreBounds
import org.ftn.vecDSL.vecDSL.Script
import org.ftn.vecDSL.vecDSL.Scroll
import org.ftn.vecDSL.vecDSL.SearchParams
import org.ftn.vecDSL.vecDSL.SetPropertyOp
import org.ftn.vecDSL.vecDSL.ShardConfig
import org.ftn.vecDSL.vecDSL.Snapshot
import org.ftn.vecDSL.vecDSL.StorageConfig
import org.ftn.vecDSL.vecDSL.StringLit
import org.ftn.vecDSL.vecDSL.SwapAlias
import org.ftn.vecDSL.vecDSL.Tenant
import org.ftn.vecDSL.vecDSL.Transaction
import org.ftn.vecDSL.vecDSL.Truncate
import org.ftn.vecDSL.vecDSL.Update
import org.ftn.vecDSL.vecDSL.Upsert
import org.ftn.vecDSL.vecDSL.VectorCollection
import org.ftn.vecDSL.vecDSL.VectorDatabase
import org.ftn.vecDSL.vecDSL.VectorField
import org.ftn.vecDSL.vecDSL.VectorIndex
import org.ftn.vecDSL.vecDSL.VectorLeg
import org.ftn.vecDSL.vecDSL.VectorSearch

import static org.ftn.vecDSL.generator.code.Code.*
import static org.ftn.vecDSL.generator.milvus.MilvusSchema.kw
import static org.ftn.vecDSL.util.ModelUtil.written

/**
 * Maps each vecDSL statement to Milvus operations in the host-language-neutral code model. Operation and
 * argument names follow pymilvus MilvusClient; composite behaviour (insert conflict handling, partial
 * updates, score normalization, recommendation vectors) is delegated to the per-language runtime module.
 */
class MilvusStatements {

	static val ADMISSION = new Admission(Admission.Key.ID_IN_HITS, true)

	/** Message of the guard that only an unmapped vecDSL class reaches; MilvusCoverageTest asserts it never fires. */
	public static val NOT_MAPPED = 'not mapped for Milvus: '
	static val PENDING = ' is not generated for Milvus by vecDSL 2.0; leave it out, or run the program on a target that generates it'
	static val METRICS = 'metrics configuration; Milvus exports Prometheus metrics on port 9091 and configures them in milvus.yaml'
	static val CLUSTER_LIMITS = 'cluster limits; Milvus sets them for the whole server in milvus.yaml (rootCoord.maxDatabaseNum, quotaAndLimits.limits.maxCollectionNum)'
	static val REPLICATION = 'a stored replication factor; Milvus sets the replica count per load request (replica_number)'
	static val NO_GENERATION = 'Milvus has no generation API (its functions are BM25, text embedding, rerank, MinHash and molecular fingerprints)'
	static val GENERATION = 'generative models; ' + NO_GENERATION
	static val IMPORT_SCHEMES = #{'s3', 'minio', 'gs', 'gcs', 'az', 'azure'}
	static val IMPORT_FORMATS = #{EImportFormat.JSON, EImportFormat.PARQUET, EImportFormat.NUMPY, EImportFormat.CSV}
	static val NO_MODEL_OBJECTS = '; Milvus has no model objects: providers are configured in milvus.yaml and used through collection functions'

	static val CLAUSES = #{
		'elementScope' -> 'within', 'asOf' -> 'as-of', 'cursor' -> 'cursor', 'withTotal' -> 'with-total',
		'explain' -> 'explain', 'mmr' -> 'mmr', 'reranker' -> 'rerank', 'highlighted' -> 'highlight',
		'sortClauses' -> 'sort', 'aggregations' -> 'aggregate', 'prefetches' -> 'prefetch', 'offset' -> 'offset',
		'groupBy' -> 'group-by', 'sliceIndex' -> 'slice', 'fuzziness' -> 'fuzziness',
		'minShouldMatch' -> 'min-should-match', 'exact' -> 'exact', 'boost' -> 'boost', 'bounds' -> 'bounds',
		'params' -> 'params', 'queryModel' -> 'model',
		'consistency' -> 'consistency'
	}

	/** Why Milvus cannot express a query clause. */
	static val REASONS = #{
		'asOf' -> 'Milvus reads only the current state of a collection',
		'cursor' -> 'Milvus pages searches by offset and scrolls by primary key, not by an opaque cursor',
		'explain' -> 'Milvus returns no score explanation',
		'withTotal' -> 'Milvus returns no total hit count with search results',
		'fuzziness' -> 'Milvus BM25 has no fuzzy matching',
		'minShouldMatch' -> 'Milvus BM25 has no minimum-should-match',
		'exact' -> 'Milvus has no per-query exact search (a FLAT index is always exhaustive)',
		'sliceIndex' -> 'Milvus has no parallel scroll slices',
		'prefetches' -> 'Milvus runs multi-stage retrieval only as hybrid search legs',
		'bounds' -> 'Milvus bounds hybrid results only per leg',
		'params' -> 'Milvus takes search parameters per hybrid leg',
		'queryModel' -> "Milvus embeds query text with the collection's text embedding function"
	}

	/** An upper bound of a leg, which the server would apply before the leg's limit. */
	public static val LEG_MAX = 'an upper similarity bound on a hybrid leg; Milvus applies it before the limit of the leg, so the leg would hold other records. Leave the upper bound out, or run the leg as a search of its own'

	/** Models are configured on the Milvus server and called there; a generated program deploys none (bucket E). */
	public static val NO_MODELS = 'Milvus embeds text and reranks hits through external model providers configured on the server (text_embedding functions, model rankers), and a generated program deploys no models'
	/** A Milvus model ranker scores each hit against query text (FunctionScore queries); a vector or recommend search has none. */
	public static val RERANK_WITHOUT_TEXT = "the 'rerank' clause on a search without query text; a Milvus model ranker scores each hit against the query text"
	/** RestoreExternalSnapshot reads the metadata URI that ExportSnapshot returns (MAPPING.md note 10). */
	public static val RESTORE_LOCATION = "restoring from a location; Milvus restores an exported snapshot from the metadata URI its export returned, whose path holds the collection and snapshot ids (snapshotstorage.GetSnapshotPaths), not from a location and a snapshot name"
	/** No Milvus operation removes an exported snapshot (MAPPING.md note 10). */
	public static val DROP_LOCATION = "dropping a snapshot at a location; Milvus drops snapshots it holds (DropSnapshot) and has no operation that removes an exported copy from external storage"
	/** The Milvus lexical highlighter marks the terms of a text query. */
	public static val HIGHLIGHT_WITHOUT_TEXT = "the 'highlight' clause on a search without text; the Milvus highlighter marks the terms of a text query"
	/** Why 'collapse' of a 'within' clause has no Milvus mapping (MAPPING.md note 14). */
	public static val NO_ELEMENT_SCORES = "the 'collapse' of a 'within' clause; collapse combines element scores, and the elements of an array of structs carry no vector this search can name ('using' names fields of the collection), while multi-vector fields have no Milvus mapping"
	/** The highlight pass of a hybrid search searches a dense field of its vector legs (MAPPING.md note 12). */
	public static val HIGHLIGHT_WITHOUT_VECTOR_LEG = "the 'highlight' clause on a hybrid search without a vector leg; Milvus hybrid requests take no highlighter, and the highlight pass over the fused hits searches the dense field of a vector leg"
	/** The Milvus lexical highlighter analyzes the text of VARCHAR fields (MAPPING.md note 12). */
	public static val HIGHLIGHT_NOT_TEXT = "highlighting a field that is not varchar or text; the Milvus lexical highlighter marks terms in analyzed VARCHAR fields"
	/** Milvus external collections are read-only (MAPPING.md note 15). */
	public static val READ_ONLY = ", which is derived from an external source; Milvus external collections are read-only (no insert, upsert, delete, import or compaction): change the source files, then refresh the collection"
	/** Milvus keys the records of an external collection by a virtual primary key (MAPPING.md note 15). */
	public static val VIRTUAL_KEY = ", which is derived from an external source; Milvus keys its records by a virtual primary key, and the runtime maps the declared key for search, get, scroll and count only: select the records with get or with a filter on the key"
	/** Milvus collection privileges and built-in privilege groups (pkg/util/constant.go, v3.0.4), accepted as written. */
	public static val MILVUS_PRIVILEGES = #{'CollectionReadOnly', 'CollectionReadWrite', 'CollectionAdmin', 'Query', 'Search',
		'IndexDetail', 'GetFlushState', 'GetLoadState', 'GetLoadingProgress', 'HasPartition', 'ShowPartitions',
		'DescribeCollection', 'DescribeAlias', 'GetStatistics', 'ListAliases', 'GetImportProgress', 'ListImport',
		'DescribeSnapshot', 'ListSnapshots', 'Load', 'Release', 'Insert', 'Delete', 'Upsert', 'Import', 'Flush', 'Compaction',
		'LoadBalance', 'CreateIndex', 'DropIndex', 'CreatePartition', 'DropPartition', 'AddCollectionField',
		'AlterCollectionSchema', 'RefreshExternalCollection', 'CreateSnapshot', 'DropSnapshot', 'CreateAlias', 'DropAlias',
		'RestoreSnapshot'}
	/**
	 * The portable privilege names: the Milvus privileges the runtime's calls need (MAPPING.md note 16). A write reads
	 * too, because the runtime looks up existing keys before an insert, reads the records an update merges and selects the
	 * keys a filtered delete removes.
	 */
	public static val PRIVILEGES = #{
		'read' -> #['CollectionReadOnly'],
		'select' -> #['Query'], 'query' -> #['Query'], 'search' -> #['Search'],
		'insert' -> #['Insert', 'Query'], 'update' -> #['Upsert', 'Query'], 'delete' -> #['Delete', 'Query'],
		'write' -> #['Insert', 'Upsert', 'Delete', 'Query'],
		'admin' -> #['CollectionAdmin'], 'all' -> #['CollectionAdmin']
	}

	val Script script
	val List<String> notes = newArrayList
	val MilvusSchema schema = new MilvusSchema(notes)
	val List<Program.Method> helpers = newArrayList
	var String current

	new(Script script) {
		this.script = script
	}

	/** The method for one statement, followed by helper methods it calls (batch queries). */
	def List<Program.Method> methods(Method statement, String name) {
		notes.clear
		helpers.clear
		current = name
		val List<Stmt> body = try {
			ADMISSION.check(statement)
			MilvusNumbers.check(statement)
			body(statement)
		} catch (Unsupported e) {
			helpers.clear
			Refusals.refused(statement, e.message)
			newArrayList(new Code.Fail(e.message) as Stmt)
		}
		val List<Program.Method> result = newArrayList
		result += new Program.Method(name, ModelUtil.parameterNames(statement), body, notes.stream.distinct.toList, newArrayList, false)
		result += helpers
		Refusals.owns(statement, result)
		result
	}

	// ---------------------------------------------------------------- DDL

	def dispatch List<Stmt> body(Create it) {
		val List<Stmt> result = newArrayList
		result += define(definition ?: target, ifNotExists)
		for (statement : nested) result += body(statement)
		result
	}

	def List<Stmt> define(Concept concept, boolean ifNotExists) {
		val List<Stmt> result = newArrayList
		switch concept {
			VectorCollection: result += schema.createCollection(concept, ifNotExists)
			Connection: {}
			VectorDatabase: {
				if (concept.metrics !== null) throw Unsupported.of(METRICS)
				for (cluster : concept.clusters) result += define(cluster, ifNotExists)
				for (database : concept.databases) result += define(database, ifNotExists)
				if (concept.auth !== null) result += define(concept.auth, ifNotExists)
			}
			Cluster: {
				if (!concept.limits.empty) throw Unsupported.of(CLUSTER_LIMITS)
				if (concept.replication !== null) throw Unsupported.of(REPLICATION)
				for (collection : concept.collections) result += schema.createCollection(collection, ifNotExists)
			}
			Database: result += database(concept, ifNotExists)
			Alias: result += run(client('create_alias', kw('collection_name', text(concept.collection.name), 'alias', text(concept.name))))
			VectorIndex: {
				val collection = indexCollection(concept)
				val field = vectorFieldOf(concept)
				val index = schema.vectorIndex(collection, field, concept)
				if (ModelUtil.vectorIndex(collection, field) === null) result += replaceIndex(collection, ModelUtil.fieldName(field), index)
				else result += createIndex(collection, index)
			}
			PayloadIndex: {
				if (concept.kind == EPayloadIndexKind.FULL_TEXT) {
					throw Unsupported.of('a full_text payload index on an existing field; Milvus enables text match only when it creates a field')
				}
				result += createIndex(indexCollection(concept), schema.payloadIndex(concept))
			}
			VectorField: result += addField(member(concept, 'a vector field'), concept)
			PayloadField: result += addField(member(concept, 'a field'), concept)
			Partition: result += createPartition(member(concept, 'a partition'), concept.name, ifNotExists)
			Tenant: result += createSlice(member(concept, 'a tenant'), concept.name, ifNotExists)
			Namespace: result += createSlice(member(concept, 'a namespace'), concept.key, ifNotExists)
			Function: result += run(client('add_collection_function', kw('collection_name', text(member(concept, 'a function').name),
				'function', schema.function(concept))))
			FileResource: {
				if (concept.path === null) throw Unsupported.of('a file resource without a path; Milvus registers a file resource by its object storage path')
				result += run(runtime('add_file_resource', kw('name', text(concept.name), 'path', text(concept.path))))
			}
			Analyzer: result += new Code.Return(runtime('check_analyzer', kw('analyzer_params', schema.analyzerParams(concept))))
			AnalyzerFilter: {
				val analyzer = EcoreUtil2.getContainerOfType(concept, Analyzer)
				if (analyzer === null) throw Unsupported.of('an analyzer filter outside an analyzer; Milvus applies token filters inside an analyzer definition')
				result += new Code.Return(runtime('check_analyzer', kw('analyzer_params', schema.analyzerParams(analyzer))))
			}
			FieldLimit: result += fieldLimit(concept)
			EmbeddingModel: throw Unsupported.of('embedding models' + NO_MODEL_OBJECTS)
			GenerativeModel: throw Unsupported.of(GENERATION)
			Reranker: throw Unsupported.of('rerankers' + NO_MODEL_OBJECTS + ' and per-search rankers')
			Quantization: throw Unsupported.of('quantization outside a vector index; Milvus sets quantization through the index type of a vector index')
			ReplicationConfig: throw Unsupported.of(REPLICATION)
			ShardConfig: throw Unsupported.of('sharding for an existing collection; Milvus fixes shards_num when it creates a collection')
			StorageConfig: throw Unsupported.of('storage settings as an object; Milvus sets mmap per collection, field or index, and storage for the whole server')
			AuthConfig: result += authentication(concept, ifNotExists)
			RoleBinding: result += createRole(concept, ifNotExists)
			MetricsConfig: throw Unsupported.of(METRICS)
			BackupSchedule: throw Unsupported.of('backup schedules; Milvus creates snapshots only on request')
			ClusterLimit: throw Unsupported.of(CLUSTER_LIMITS)
			CollectionLimit: throw Unsupported.of('collection limits; Milvus sets them for the whole server in milvus.yaml (proxy.maxFieldNum, proxy.maxShardNum, proxy.maxDimension, rootCoord.maxPartitionNum)')
			default: throw Unsupported.of(NOT_MAPPED + concept.eClass.name)
		}
		result
	}

	/**
	 * The collection of a member concept: its container, or the collection of the enclosing create. Milvus creates fields,
	 * partitions, tenants and functions only inside a collection.
	 */
	def private VectorCollection member(EObject concept, String what) {
		val direct = ModelUtil.owningCollection(concept)
		if (direct !== null) return direct
		val statement = EcoreUtil2.getContainerOfType(concept, Create)
		val outer = if (statement === null) null else statement.eContainer
		if (outer instanceof Create) {
			val enclosing = (outer as Create).definition ?: (outer as Create).target
			if (enclosing instanceof VectorCollection) return enclosing as VectorCollection
		}
		throw Unsupported.of(what + ' outside a collection; Milvus creates it only inside a collection')
	}

	/** A tenant or namespace: a value of the partition key when the collection declares one, otherwise a partition. */
	def private List<Stmt> createSlice(VectorCollection collection, String slice, boolean ifNotExists) {
		if (ModelUtil.partitionKey(collection) !== null) return newArrayList
		createPartition(collection, slice, ifNotExists)
	}

	def private List<Stmt> createPartition(VectorCollection collection, String partition, boolean ifNotExists) {
		val args = kw('collection_name', text(collection.name), 'partition_name', text(partition))
		val create = run(client('create_partition', args))
		if (!ifNotExists) return newArrayList(create)
		newArrayList(new Code.When(runtime('has_partition', args), true, #[create]) as Stmt)
	}

	/**
	 * Users and roles (MAPPING.md note 17): the roles are created with their privileges; username_password inside a
	 * deployment whose connection names a user creates that user with the password its variable holds and grants it the
	 * roles; otherwise (none, token, or no user named) the client authenticates with the program connection's credentials
	 * (a user:password token) and nothing more is created.
	 */
	def private List<Stmt> authentication(AuthConfig auth, boolean ifNotExists) {
		switch auth.type {
			case EAuthType.API_KEY: throw Unsupported.of('api_key authentication; a self-hosted Milvus authenticates users by name and password (a user:password token), and API keys are a Zilliz Cloud feature')
			case EAuthType.MTLS: throw Unsupported.of('mtls authentication; Milvus configures mutual TLS for the whole server in milvus.yaml (common.security.tlsMode 2 with tls.serverPemPath, tls.serverKeyPath and tls.caPemPath), and a client needs three certificate files that the clause cannot name')
			case EAuthType.SSO: throw Unsupported.of('sso authentication; Milvus authenticates users by name and password only')
			default: {}
		}
		if (auth.token instanceof StringLit) throw Unsupported.of('a secret written in the script; read it from an environment variable with env(...)')
		if (auth.certificatePath !== null) throw Unsupported.of('client certificates; Milvus configures TLS for the whole server in milvus.yaml (tls.*)')
		if (auth.cmekKeyId !== null || auth.fieldEncryption) throw Unsupported.of('customer-managed keys and field encryption; Milvus configures encryption at rest for the whole server, not per program')
		if (auth.auditLog) throw Unsupported.of('audit logs; Milvus writes proxy access logs that milvus.yaml configures (proxy.accessLog), not per program')
		val List<Stmt> result = newArrayList
		for (binding : auth.roles) result += createRole(binding, ifNotExists)
		val connection = EcoreUtil2.getContainerOfType(auth, VectorDatabase)?.connection
		if (auth.type == EAuthType.USERNAME_PASSWORD && connection?.username !== null) {
			if (connection.password === null) {
				throw Unsupported.of("a user without a password; name the variable that holds it with 'password env(...)' in the deployment's connection")
			}
			if (connection.password instanceof StringLit) throw Unsupported.of('a secret written in the script; read it from an environment variable with env(...)')
			result += run(runtime('create_user', kw('user_name', text(connection.username), 'password', Literals.of(connection.password),
				'roles', texts(auth.roles.map[roleName]), 'if_not_exists', flag(ifNotExists))))
		}
		result
	}

	/** Dropping the authentication settings removes what they created: the user, then the roles. */
	def private List<Stmt> dropAuthentication(AuthConfig auth, boolean ifExists) {
		val List<Stmt> result = newArrayList
		val connection = EcoreUtil2.getContainerOfType(auth, VectorDatabase)?.connection
		if (auth.type == EAuthType.USERNAME_PASSWORD && connection?.username !== null) {
			result += run(runtime('drop_user', kw('user_name', text(connection.username), 'if_exists', flag(ifExists))))
		}
		for (binding : auth.roles) result += run(runtime('drop_role', kw('role_name', text(binding.roleName), 'if_exists', flag(ifExists))))
		result
	}

	/**
	 * A role and its privileges (MAPPING.md note 16): create_role, then grant_privilege_v2 per privilege on the collection
	 * (or on every collection of the default database). Milvus enforces it only when authorization is enabled on the server.
	 */
	def private List<Stmt> createRole(RoleBinding binding, boolean ifNotExists) {
		val collection = if (binding.collection === null) '*' else binding.collection.name
		val database = EcoreUtil2.getContainerOfType(binding.collection, Database)?.name ?: defaultDatabase
		val List<String> granted = newArrayList
		for (privilege : binding.privileges) {
			val names = PRIVILEGES.get(privilege.toLowerCase) ?: (if (MILVUS_PRIVILEGES.contains(privilege)) #[privilege] else null)
			if (names === null) {
				throw Unsupported.of("privilege '" + privilege + "'; Milvus roles take " + PRIVILEGES.keySet.sort.join(', ')
					+ ' or a Milvus collection privilege or privilege group (for example Search, Query, Insert, CollectionReadWrite)')
			}
			for (name : names) if (!granted.contains(name)) granted += name
		}
		val List<Expr> grants = newArrayList
		for (name : granted) grants += kw('privilege', text(name), 'collection_name', text(collection), 'db_name', text(database))
		#[run(runtime('create_role', kw('role_name', text(binding.roleName), 'grants', items(grants), 'if_not_exists', flag(ifNotExists))))]
	}

	/** Refuses a write to a collection derived from an external source (MAPPING.md note 15). */
	def private void readOnly(VectorCollection collection, String what) {
		if (collection !== null && collection.external !== null) throw Unsupported.of(what + ' to collection ' + collection.name + READ_ONLY)
	}

	/** Refuses a statement that looks records up by Milvus's primary key on a collection derived from an external source. */
	def private void keyedLookup(VectorCollection collection, String what) {
		if (collection.external !== null) throw Unsupported.of(what + ' on collection ' + collection.name + VIRTUAL_KEY)
	}

	/** On a collection derived from an external source the declared key is a source-backed field (MAPPING.md note 15). */
	def private void sourceKey(Entries args, VectorCollection collection) {
		if (collection.external !== null) args.put('key_field', text(primaryKey(collection)))
	}

	/** A field added to an existing collection: Milvus requires added fields to be nullable and vector fields to be indexed. */
	def private List<Stmt> addField(VectorCollection collection, Field field) {
		val args = schema.fieldArgs(collection, field)
		args.put('nullable', flag(true))
		val List<Stmt> result = newArrayList
		result += run(client('add_collection_field', kw('collection_name', text(collection.name), 'field', make('Field', args))))
		if (field instanceof VectorField) {
			val vector = field as VectorField
			result += createIndex(collection, schema.vectorIndex(collection, vector, ModelUtil.vectorIndex(collection, vector)))
		}
		result
	}

	def private List<Stmt> fieldLimit(FieldLimit limit) {
		val field = EcoreUtil2.getContainerOfType(limit, Field)
		if (field === null) throw Unsupported.of('a field limit outside a field; Milvus stores limits as field parameters')
		val key = switch limit.type {
			case ARRAY_LEN: 'max_capacity'
			case MAX_SIZE: 'max_length'
			case VECTOR_DIM: throw Unsupported.of('changing a vector dimension; Milvus fixes dim when it creates a field')
		}
		val collection = member(field, 'a field')
		#[run(runtime('alter_field', kw('collection_name', text(collection.name), 'field_name', text(ModelUtil.fieldName(field)),
			'field_params', entries(#{key -> num(limit.value)}))))]
	}

	def private List<Stmt> database(Database database, boolean ifNotExists) {
		val name = text(database.name)
		val create = run(client('create_database', kw('db_name', name)))
		val List<Stmt> result = newArrayList
		result += if (ifNotExists) new Code.When(runtime('has_database', kw('db_name', name)), true, #[create]) else create
		result += run(client('use_database', kw('db_name', name)))
		for (collection : database.collections) result += schema.createCollection(collection, ifNotExists)
		result += run(client('use_database', kw('db_name', text(defaultDatabase))))
		result
	}

	/**
	 * Milvus keeps one index per vector field, and drops it only from a released collection. A collection whose definition
	 * names no index of a vector field gets an automatic one, named after the field.
	 */
	def private List<Stmt> replaceIndex(VectorCollection collection, String previous, Make index) {
		val name = text(collection.name)
		#[
			run(client('release_collection', kw('collection_name', name))),
			run(client('drop_index', kw('collection_name', name, 'index_name', text(previous)))),
			createIndex(collection, index),
			run(client('load_collection', kw('collection_name', name)))
		]
	}

	def private Stmt createIndex(VectorCollection collection, Make index) {
		run(client('create_index', kw('collection_name', text(collection.name), 'index_params', items(#[index]))))
	}

	def dispatch List<Stmt> body(Alter it) {
		val concept = target
		if (!(concept instanceof VectorCollection)) {
			throw Unsupported.of('altering a ' + concept.eClass.name + '; Milvus renames and evolves collections only')
		}
		val collection = concept as VectorCollection
		val List<Stmt> result = newArrayList
		for (operation : operations) result += alter(collection, operation)
		if (newName !== null) result += run(client('rename_collection', kw('old_name', text(collection.name), 'new_name', text(newName))))
		result
	}

	def private List<Stmt> alter(VectorCollection collection, AlterOperation operation) {
		val name = text(collection.name)
		if (operation instanceof AddFieldOp) readOnly(collection, 'added fields')
		switch operation {
			AddFieldOp: addField(collection, operation.newField)
			DropFieldOp: #[run(runtime('drop_field', kw('collection_name', name, 'field_name', text(ModelUtil.fieldName(operation.field)))))]
			RenameFieldOp: throw Unsupported.of('renaming a field; Milvus adds and drops fields but cannot rename them')
			SetPropertyOp: #[run(client('alter_collection_properties', kw('collection_name', name, 'properties', propertyEntry(operation))))]
			AddAliasOp: #[run(client('create_alias', kw('collection_name', name, 'alias', text(operation.newAlias.name))))]
			AddFunctionOp: #[run(client('add_collection_function', kw('collection_name', name, 'function', schema.function(operation.newFunction))))]
			DropFunctionOp: #[run(client('drop_collection_function', kw('collection_name', name, 'function_name', text(operation.function.name))))]
			default: throw Unsupported.of(NOT_MAPPED + operation.eClass.name)
		}
	}

	/** The Milvus collection property for a portable one; the values are strings, as the server stores them. */
	def private Entries propertyEntry(SetPropertyOp operation) {
		val value = Literals.of(operation.value)
		switch operation.property {
			case TTL: {
				val seconds = if (value instanceof Code.Num) text(Py.num(value.value)) else value
				entries(#{'collection.ttl.seconds' -> seconds})
			}
			case DESCRIPTION: entries(#{'collection.description' -> value})
			case CONSISTENCY: {
				if (!(value instanceof Code.Text)) throw Unsupported.of('a consistency that is not a level name')
				val level = EConsistencyLevel.get((value as Code.Text).value)
				if (level === null) throw Unsupported.of('consistency ' + (value as Code.Text).value)
				entries(#{'consistency_level' -> text((schema.consistency(level) as Code.Sym).name)})
			}
			case DYNAMIC: {
				if (!(value instanceof Code.Flag)) throw Unsupported.of('a dynamic setting that is not true or false')
				entries(#{'dynamicfield.enabled' -> text(String.valueOf((value as Code.Flag).value))})
			}
			case DELETION_PROTECTION: throw Unsupported.of('deletion-protection; Milvus has no collection property that blocks dropping a collection')
			case TAGS: throw Unsupported.of('collection tags; Milvus collections have no tags')
		}
	}

	def dispatch List<Stmt> body(Drop it) {
		val concept = target
		switch concept {
			VectorCollection: {
				val name = text(concept.name)
				val List<Stmt> steps = newArrayList
				if (aliased(concept)) steps += run(runtime('drop_aliases', kw('collection_name', name)))
				steps += run(client('drop_collection', kw('collection_name', name)))
				if (ifExists) #[new Code.When(runtime('has_collection', kw('collection_name', name)), false, steps) as Stmt] else steps
			}
			Alias: #[run(client('drop_alias', kw('alias', text(concept.name))))]
			Partition: dropPartition(member(concept, 'a partition'), concept.name)
			Tenant: dropSlice(member(concept, 'a tenant'), concept.name)
			Namespace: dropSlice(member(concept, 'a namespace'), concept.key)
			VectorIndex: dropIndex(indexCollection(concept), concept)
			PayloadIndex: dropIndex(indexCollection(concept), concept)
			Database: #[run(client('drop_database', kw('db_name', text(concept.name))))]
			VectorField: #[dropField(concept)]
			PayloadField: #[dropField(concept)]
			Function: {
				val collection = member(concept, 'a function')
				#[run(client('drop_collection_function', kw('collection_name', text(collection.name), 'function_name', text(concept.name))))]
			}
			FileResource: #[run(runtime('remove_file_resource', kw('name', text(concept.name))))]
			Connection: throw Unsupported.of('dropping a connection; a connection is the program endpoint, not a Milvus object')
			VectorDatabase: throw Unsupported.of('dropping a deployment; Milvus drops collections and logical databases, not the server')
			Cluster: throw Unsupported.of('dropping a cluster; Milvus drops collections and logical databases, not the cluster')
			Analyzer: throw Unsupported.of('dropping an analyzer; Milvus stores analyzers inside field definitions, not as objects')
			AnalyzerFilter: throw Unsupported.of('dropping an analyzer filter; Milvus stores analyzers inside field definitions, not as objects')
			FieldLimit: throw Unsupported.of('dropping a field limit; Milvus requires max_length and max_capacity on their fields')
			EmbeddingModel: throw Unsupported.of('embedding models' + NO_MODEL_OBJECTS)
			GenerativeModel: throw Unsupported.of(GENERATION)
			Reranker: throw Unsupported.of('rerankers' + NO_MODEL_OBJECTS + ' and per-search rankers')
			Quantization: throw Unsupported.of('dropping quantization; Milvus sets quantization through the index type of a vector index')
			ReplicationConfig: throw Unsupported.of(REPLICATION)
			ShardConfig: throw Unsupported.of('dropping sharding; Milvus fixes shards_num when it creates a collection')
			StorageConfig: throw Unsupported.of('storage settings as an object; Milvus sets mmap per collection, field or index, and storage for the whole server')
			AuthConfig: dropAuthentication(concept, ifExists)
			RoleBinding: #[run(runtime('drop_role', kw('role_name', text(concept.roleName), 'if_exists', flag(ifExists))))]
			MetricsConfig: throw Unsupported.of(METRICS)
			BackupSchedule: throw Unsupported.of('backup schedules; Milvus creates snapshots only on request')
			ClusterLimit: throw Unsupported.of(CLUSTER_LIMITS)
			CollectionLimit: throw Unsupported.of('collection limits; Milvus sets them for the whole server in milvus.yaml (proxy.maxFieldNum, proxy.maxShardNum, proxy.maxDimension, rootCoord.maxPartitionNum)')
			default: throw Unsupported.of(NOT_MAPPED + 'dropping a ' + concept.eClass.name)
		}
	}

	/**
	 * Whether the script gives the collection an alias (declared, added or swapped to it). Milvus refuses to drop a collection
	 * that still has aliases, so such a drop removes them first.
	 */
	def private boolean aliased(VectorCollection collection) {
		EcoreUtil2.getAllContentsOfType(script, Alias).exists[alias | alias.collection === collection]
			|| EcoreUtil2.getAllContentsOfType(script, SwapAlias).exists[swap | swap.newCollection === collection]
	}

	def private Stmt dropField(Field field) {
		run(runtime('drop_field', kw('collection_name', text(member(field, 'a field').name), 'field_name', text(ModelUtil.fieldName(field)))))
	}

	def private List<Stmt> dropPartition(VectorCollection collection, String partition) {
		val name = text(collection.name)
		#[
			run(client('release_partitions', kw('collection_name', name, 'partition_names', texts(#[partition])))),
			run(client('drop_partition', kw('collection_name', name, 'partition_name', text(partition))))
		]
	}

	/** Dropping a tenant or namespace removes its records: its partition, or its rows when it is a partition key value. */
	def private List<Stmt> dropSlice(VectorCollection collection, String slice) {
		val key = ModelUtil.partitionKey(collection)
		if (key === null) return dropPartition(collection, slice)
		#[new Code.Return(runtime('delete_rows', kw('collection_name', text(collection.name),
			'filter', text(ModelUtil.fieldName(key) + ' == ' + Py.str(slice))))) as Stmt]
	}

	/** Milvus drops a vector index only while the collection is released. */
	def private List<Stmt> dropIndex(VectorCollection collection, Index index) {
		val name = text(collection.name)
		val drop = run(client('drop_index', kw('collection_name', name, 'index_name', text(index.name))))
		if (index instanceof VectorIndex) #[run(client('release_collection', kw('collection_name', name))), drop] else #[drop]
	}

	// ---------------------------------------------------------------- DML

	def dispatch List<Stmt> body(Insert it) {
		readOnly(collection, 'inserts')
		statementTtl(it, collection)
		schema.note(it, 'writeConsistency', 'recordCountHint')
		val args = kw('collection_name', text(collection.name), 'rows', rows(source), 'primary_key', text(primaryKey(collection)))
		if (written(it, 'onConflict')) args.put('on_conflict', text(onConflict.literal))
		if (collection.autoId) args.put('auto_id', flag(true))
		lengths(args, collection)
		writeScope(args, collection, namespace, tenant, partition)
		write('insert_rows', args)
	}

	def dispatch List<Stmt> body(Upsert it) {
		readOnly(collection, 'upserts')
		statementTtl(it, collection)
		schema.note(it, 'writeConsistency', 'recordCountHint')
		val args = kw('collection_name', text(collection.name), 'rows', rows(source))
		lengths(args, collection)
		writeScope(args, collection, namespace, tenant, partition)
		if (written(it, 'batchSize')) args.put('batch_size', num(batchSize))
		write('upsert_rows', args)
	}

	def dispatch List<Stmt> body(Update it) {
		readOnly(collection, 'updates')
		if (written(it, 'ifVersion')) throw Unsupported.of('if-version; Milvus writes have no version condition')
		schema.note(it, 'writeConsistency', 'recordCountHint')
		val where = scopedFilter(collection, filter, namespace, tenant)
		val args = kw('collection_name', text(collection.name), 'primary_key', text(primaryKey(collection)))
		if (!ids.empty) args.put('ids', items(ids.map[MilvusNumbers.of(it)]))
		if (!where.empty) args.put('filter', where.code)
		if (values !== null) args.put('values', record(values))
		if (source !== null) args.put('rows', rows(source))
		if (written(it, 'mode')) args.put('mode', text(mode.literal))
		if (!removedFields.empty) args.put('remove', texts(removedFields.map[ModelUtil.fieldName(it)]))
		if (!appendFields.empty) args.put('append', texts(appendFields.map[ModelUtil.fieldName(it)]))
		if (!arrayRemoveFields.empty) args.put('pull', texts(arrayRemoveFields.map[ModelUtil.fieldName(it)]))
		lengths(args, collection)
		partitionName(args, collection, namespace, tenant, partition)
		write('update_rows', args)
	}

	def dispatch List<Stmt> body(Delete it) {
		readOnly(collection, 'deletes')
		schema.note(it, 'writeConsistency')
		val where = scopedFilter(collection, filter, namespace, tenant)
		if (written(it, 'deleteLimit')) return deleteFirst(it, where)
		if (deleteAll && ids.empty && where.empty) {
			if (namespace === null && tenant === null && partition === null) {
				return #[new Code.Return(runtime('delete_all', kw('collection_name', text(collection.name)))) as Stmt]
			}
			return deleteFirst(it, where)
		}
		val args = kw('collection_name', text(collection.name))
		if (!ids.empty && where.empty) args.put('ids', items(ids.map[MilvusNumbers.of(it)]))
		if (!ids.empty && !where.empty) where.add(primaryKey(collection) + ' in [' + ids.map[where.value(it)].join(', ') + ']')
		if (!where.empty) args.put('filter', where.code)
		partitionName(args, collection, namespace, tenant, partition)
		write('delete_rows', args)
	}

	/**
	 * Deletes by keys the runtime selects: the first n matching records in primary key order (Milvus deletes take no
	 * limit), or every record of a partition (a Milvus delete needs ids or a filter).
	 */
	def private List<Stmt> deleteFirst(Delete delete, MilvusFilter where) {
		val collection = delete.collection
		if (!delete.ids.empty) where.add(primaryKey(collection) + ' in [' + delete.ids.map[where.value(it)].join(', ') + ']')
		val args = kw('collection_name', text(collection.name), 'primary_key', text(primaryKey(collection)))
		if (written(delete, 'deleteLimit')) args.put('limit', num(delete.deleteLimit))
		if (!where.empty) args.put('filter', where.code)
		partitionName(args, collection, delete.namespace, delete.tenant, delete.partition)
		write('delete_matching', args)
	}

	def private static void lengths(Entries args, VectorCollection collection) {
		val lengths = MilvusSchema.lengths(collection)
		if (lengths !== null) args.put('lengths', lengths)
	}

	def private void statementTtl(EObject statement, VectorCollection collection) {
		if (!written(statement, 'ttlSeconds')) return;
		if (collection.ttlField !== null) throw Unsupported.of('per-statement ttl on a collection with a ttl-field' + PENDING)
		throw Unsupported.of('per-statement ttl; Milvus expires records by the collection ttl or by a timestamptz ttl field')
	}

	def dispatch List<Stmt> body(BulkImport it) {
		readOnly(collection, 'imports')
		if (continuous) throw Unsupported.of('continuous import; a Milvus import job reads a fixed set of files')
		val scheme = if (location.contains('://')) location.substring(0, location.indexOf('://')) else 'file'
		if (scheme != 'file') return serverImport(it, scheme)
		if (if (written(it, 'format')) format == EImportFormat.CSV else location.toLowerCase.endsWith('.csv')) {
			throw Unsupported.of('a CSV file of the machine that runs the program; the program would send its cells as text, which Milvus takes for text fields only.'
				+ ' Convert the file to JSON Lines, or put it into the bucket of the server, which reads CSV itself')
		}
		schema.note(it, 'parallelism', 'async')
		val read = kw('location', text(location))
		if (written(it, 'format')) read.put('format', text(format.literal))
		val args = kw('collection_name', text(collection.name), 'rows', runtime('read_records', read))
		val upsert = written(it, 'onConflict') && (onConflict == EConflictPolicy.UPDATE || onConflict == EConflictPolicy.REPLACE)
		if (!upsert) args.put('primary_key', text(primaryKey(collection)))
		if (!upsert && written(it, 'onConflict')) args.put('on_conflict', text(onConflict.literal))
		lengths(args, collection)
		writeScope(args, collection, namespace, tenant, null)
		if (written(it, 'batchSize')) args.put('batch_size', num(batchSize))
		#[new Code.Return(runtime(if (upsert) 'upsert_rows' else 'insert_rows', args))]
	}

	/**
	 * A Milvus import job (REST /v2/vectordb/jobs/import): the server reads the file from its own bucket, so the path is
	 * the location without scheme and bucket.
	 */
	def private List<Stmt> serverImport(BulkImport job, String scheme) {
		if (!IMPORT_SCHEMES.contains(scheme)) throw Unsupported.of('import from ' + scheme + '; Milvus imports files from its object storage bucket')
		if (written(job, 'onConflict')) throw Unsupported.of("the 'on-conflict' clause with a server-side import; Milvus import jobs take no conflict policy")
		if (written(job, 'format') && !IMPORT_FORMATS.contains(job.format)) {
			throw Unsupported.of('import format ' + job.format.literal + '; Milvus imports JSON, JSON Lines, Parquet, NumPy and CSV files')
		}
		schema.note(job, 'batchSize', 'parallelism')
		val path = job.location.substring(scheme.length + 3)
		if (!path.contains('/')) throw Unsupported.of('an import location without an object path')
		val args = kw('collection_name', text(job.collection.name), 'files', items(#[texts(#[path.substring(path.indexOf('/') + 1)])]))
		val collection = job.collection
		val slice = job.tenant?.name ?: job.namespace
		if (job.partition !== null || (slice !== null && ModelUtil.partitionKey(collection) === null)) {
			args.put('partition_name', text(job.partition?.name ?: slice))
		} else if (slice !== null) {
			throw Unsupported.of('a tenant or namespace with a server-side import into a partition-key collection; the import file must carry the key')
		}
		args.put('wait', flag(!job.async))
		#[new Code.Return(runtime('bulk_import', args))]
	}

	def dispatch List<Stmt> body(Transaction it) {
		throw Unsupported.of('multi-statement transactions; Milvus has no transaction API (every write commits on its own)')
	}

	/**
	 * Milvus 3 acknowledges a write only after logging it, and strong reads see it at once, so 'wait' needs no
	 * flush; flushing per write would also hit the server's flush rate limit (one per collection every 10 s).
	 */
	def private List<Stmt> write(String op, Entries args) {
		#[new Code.Return(runtime(op, args))]
	}

	// ---------------------------------------------------------------- operations

	def dispatch List<Stmt> body(Load it) {
		val args = kw('collection_name', text(collection.name))
		if (!partitions.empty) args.put('partition_names', texts(partitions.map[it.name]))
		extensions(args, it)
		#[run(client(if (partitions.empty) 'load_collection' else 'load_partitions', args))]
	}

	def dispatch List<Stmt> body(Release it) {
		val args = kw('collection_name', text(collection.name))
		if (!partitions.empty) args.put('partition_names', texts(partitions.map[it.name]))
		#[run(client(if (partitions.empty) 'release_collection' else 'release_partitions', args))]
	}

	def dispatch List<Stmt> body(Flush it) {
		#[run(client('flush', kw('collection_name', text(collection.name))))]
	}

	def dispatch List<Stmt> body(Compact it) {
		readOnly(collection, 'compaction')
		schema.note(it, 'targetSegments')
		if (!schema.extValues(it).empty) throw Unsupported.of('compaction options (clustering, L0, target size)' + PENDING)
		#[new Code.Return(runtime('compact', kw('collection_name', text(collection.name), 'wait', flag(!async))))]
	}

	def dispatch List<Stmt> body(Describe it) {
		val args = kw('collection_name', text(collection.name))
		if (includeStats) args.put('stats', flag(true))
		if (includeIndexProgress) args.put('index_progress', flag(true))
		#[new Code.Return(runtime('describe', args))]
	}

	/** A text_embedding function field that the server backfills needs a model provider on the server (bucket E, MAPPING.md note 7). */
	def dispatch List<Stmt> body(EmbeddingMigration it) {
		throw Unsupported.of('embedding migration; ' + NO_MODELS)
	}

	def dispatch List<Stmt> body(Snapshot it) {
		snapshotScope(it, scope)
		if (incremental) throw Unsupported.of('incremental snapshots; a Milvus snapshot always records the whole collection')
		if (tenant !== null) throw Unsupported.of('tenant snapshots; Milvus snapshots whole collections')
		val args = kw('collection_name', text(collection.name), 'snapshot_name', text(snapshotName ?: name))
		if (description !== null) args.put('description', text(description))
		if (location === null) return #[run(runtime('create_snapshot', args))]
		// a copy at a location: the snapshot, then its export with the server's storage credentials (MAPPING.md note 13)
		#[run(runtime('create_snapshot', args)), run(runtime('export_snapshot', kw('collection_name', text(collection.name),
			'snapshot_name', text(snapshotName ?: name), 'location', text(location))))]
	}

	/** Restores into a new collection: Milvus requires an absent target and keeps a snapshot with its source collection. */
	def dispatch List<Stmt> body(Restore it) {
		snapshotScope(it, scope)
		if (location !== null) throw Unsupported.of(RESTORE_LOCATION)
		val source = snapshotSource(snapshotName)
		if (source === collection) {
			throw Unsupported.of('restoring a snapshot into the collection it was taken from; Milvus restores only into a collection that does not exist')
		}
		val args = kw('snapshot_name', text(snapshotName), 'collection_name', text(collection.name))
		if (source !== null) args.put('source_collection_name', text(source.name))
		args.put('wait', flag(!async))
		#[new Code.Return(runtime('restore_snapshot', args))]
	}

	def dispatch List<Stmt> body(DropSnapshot it) {
		if (location !== null) throw Unsupported.of(DROP_LOCATION)
		val args = kw('snapshot_name', text(snapshotName))
		val source = snapshotSource(snapshotName)
		if (source !== null) args.put('collection_name', text(source.name))
		#[run(runtime('drop_snapshot', args))]
	}

	def private void snapshotScope(EObject statement, ESnapshotScope requested) {
		if (written(statement, 'scope') && requested != ESnapshotScope.COLLECTION) {
			throw Unsupported.of(requested.literal + ' snapshots; Milvus snapshots one collection at a time')
		}
	}

	/** The collection a snapshot of this script was taken from; the runtime searches every collection otherwise. */
	def private VectorCollection snapshotSource(String snapshot) {
		for (taken : EcoreUtil2.getAllContentsOfType(script, Snapshot)) {
			if ((taken.snapshotName ?: taken.name) == snapshot) return taken.collection
		}
		null
	}

	/** A materialized point-in-time copy: snapshot, restore under the new name, drop the snapshot. */
	def dispatch List<Stmt> body(Clone it) {
		if (sourceDatabase !== null) throw Unsupported.of('cloning a logical database' + PENDING)
		if (written(it, 'mode') && mode == ECloneMode.SHALLOW) throw Unsupported.of('shallow clones; a Milvus restore copies the segment files')
		if (asOf !== null) throw Unsupported.of("the 'as-of' clause; Milvus snapshots record the current state only")
		#[new Code.Return(runtime('clone_collection', kw('collection_name', text(sourceCollection.name), 'target_name', text(targetName))))]
	}

	/**
	 * Reads the source files again (MAPPING.md note 15): refresh_external_collection, then, unless async, its progress until
	 * the job completes and a reload, so that the next statement reads the refreshed records; a job of the collection that is
	 * still running is waited for first (Milvus runs one refresh job per collection at a time).
	 */
	def dispatch List<Stmt> body(RefreshExternal it) {
		if (collection.external === null) throw Unsupported.of('refreshing ' + collection.name + ', which is not derived from an external source')
		#[run(runtime('refresh_external', kw('collection_name', text(collection.name), 'wait', flag(!async))))]
	}

	def dispatch List<Stmt> body(RebuildIndex it) {
		val collection = indexCollection(index)
		val definition = index
		val name = text(collection.name)
		switch definition {
			VectorIndex: replaceIndex(collection, definition.name, schema.vectorIndex(collection, vectorFieldOf(definition), definition))
			PayloadIndex: {
				if (definition.kind == EPayloadIndexKind.FULL_TEXT) {
					throw Unsupported.of('rebuilding a full_text payload index; Milvus builds text match with the field')
				}
				#[
				run(client('drop_index', kw('collection_name', name, 'index_name', text(definition.name)))),
				createIndex(collection, schema.payloadIndex(definition))
				]
			}
			default: throw Unsupported.of(NOT_MAPPED + definition.eClass.name)
		}
	}

	def dispatch List<Stmt> body(SwapAlias it) {
		#[run(client('alter_alias', kw('collection_name', text(newCollection.name), 'alias', text(alias.name))))]
	}

	def dispatch List<Stmt> body(Truncate it) {
		readOnly(collection, 'truncation')
		if (namespace === null) {
			return #[run(client('truncate_collection', kw('collection_name', text(collection.name))))]
		}
		val where = scopedFilter(collection, null, namespace, null)
		val args = kw('collection_name', text(collection.name))
		if (!where.empty) {
			args.put('filter', where.code)
			return #[new Code.Return(runtime('delete_rows', args)) as Stmt]
		}
		args.put('primary_key', text(primaryKey(collection)))
		partitionName(args, collection, namespace, null, null)
		#[new Code.Return(runtime('delete_matching', args))]
	}

	def dispatch List<Stmt> body(ListObjects it) {
		val slices = kind == EListKind.TENANTS || kind == EListKind.NAMESPACES
		if (slices && scope instanceof VectorCollection && ModelUtil.partitionKey(scope as VectorCollection) !== null) {
			throw Unsupported.of('listing the tenants or namespaces of a partition-key collection; Milvus does not enumerate partition key values')
		}
		if (slices && !(scope instanceof VectorCollection)) throw Unsupported.of('listing tenants or namespaces without a collection; Milvus partitions belong to a collection')
		val args = kw('kind', text(kind.literal))
		if (slices) args.put('only', texts(sliceNames(scope as VectorCollection, kind == EListKind.TENANTS)))
		if (scope !== null) args.put('scope', text(scope.eGet(scope.eClass.getEStructuralFeature('name')) as String))
		if (prefix !== null) args.put('prefix', text(prefix))
		if (written(it, 'listLimit')) args.put('limit', num(listLimit))
		#[new Code.Return(runtime('list_objects', args))]
	}

	/** The tenants (or namespace keys) this script declares for a collection, inside it or in nested creates. */
	def private List<String> sliceNames(VectorCollection collection, boolean tenants) {
		val List<String> names = newArrayList
		for (concept : EcoreUtil2.getAllContentsOfType(script, Concept)) {
			if (concept instanceof Tenant && tenants || concept instanceof Namespace && !tenants) {
				val owner = try member(concept, 'a slice') catch (Unsupported e) null
				if (owner === collection) names += if (concept instanceof Tenant) (concept as Tenant).name else (concept as Namespace).key
			}
		}
		names
	}

	def dispatch List<Stmt> body(AwaitIndex it) {
		val collection = indexCollection(index)
		val field = switch definition : index {
			VectorIndex: ModelUtil.fieldName(vectorFieldOf(definition))
			PayloadIndex: MilvusFilter.path(definition.target)
		}
		val args = kw('collection_name', text(collection.name), 'index_name', text(index.name), 'field_name', text(field))
		if (written(it, 'state')) args.put('until', text(state.literal))
		if (written(it, 'timeoutSeconds')) args.put('timeout', num(timeoutSeconds))
		#[new Code.Return(runtime('await_index', args))]
	}

	// ---------------------------------------------------------------- queries

	def dispatch List<Stmt> body(VectorSearch it) {
		reject(it, 'asOf', 'cursor', 'withTotal', 'explain', 'prefetches', 'exact')
		if (!highlighted.empty) throw Unsupported.of(HIGHLIGHT_WITHOUT_TEXT)
		if (reranker !== null) throw Unsupported.of(RERANK_WITHOUT_TEXT)
		reject(it, 'queryModel')
		val field = searchField(collection, vectorField)
		val List<Stmt> prelude = newArrayList
		val data = queryData(input, collection, field, 'query_vector', prelude)
		val metric = if (written(it, 'metric')) schema.metricName(it.metric) else schema.metric(collection, field, ModelUtil.vectorIndex(collection, field))
		val where = scopedFilter(collection, filter, namespace, tenant)
		if (elementScope !== null) {
			if (written(elementScope, 'collapse') || written(elementScope, 'collapseK')) throw Unsupported.of(NO_ELEMENT_SCORES)
			where.add(where.element(elementScope.field, elementScope.condition))
		}
		search(it, collection, field, prelude, data, metric, where, boost, null)
	}

	def dispatch List<Stmt> body(KeywordSearch it) {
		reject(it, 'asOf', 'cursor', 'withTotal', 'explain', 'fuzziness', 'minShouldMatch')
		if (reranker !== null) throw Unsupported.of("the 'rerank' clause; " + NO_MODELS)
		if (searchFields.exists[written(it, 'boost')]) throw Unsupported.of('per-field boosts in keyword search; Milvus BM25 scores one sparse field per search, without field weights')
		if (input.kind != EQueryInputMode.TEXT) throw Unsupported.of('keyword search with ' + input.kind.literal + ' input; Milvus BM25 takes query text')
		val function = bm25Function(collection, searchFields.map[it.field])
		val sparse = function.outputs.head as VectorField
		val textField = ModelUtil.fieldName(if (searchFields.empty) function.inputs.head else searchFields.head.field)
		val where = scopedFilter(collection, filter, namespace, tenant)
		textMatch(where, textField, input.value, if (written(it, 'textQueryType')) textQueryType else ETextQueryType.MATCH,
			written(it, 'matchOperator') && matchOperator == EMatchOperator.AND, if (written(it, 'slop')) slop else null)
		search(it, collection, sparse, newArrayList, vector('text', Literals.of(input.value)), 'BM25', where, boost,
			highlighter(collection, highlighted, #[Literals.of(input.value)]))
	}

	/**
	 * The filter that narrows a BM25 search to a phrase, a phrase prefix or the texts with every term: BM25 itself matches any
	 * term. A null slop leaves Milvus's default of 0.
	 */
	def private void textMatch(MilvusFilter where, String field, Literal text, ETextQueryType type, boolean everyTerm, Integer slop) {
		switch type {
			case MATCH: {}
			case PHRASE,
			case PHRASE_PREFIX: where.add('PHRASE_MATCH(' + field + ', ' + where.value(text) + (if (slop === null) '' else ', ' + slop) + ')')
			default: throw Unsupported.of('text-query ' + type.literal + '; Milvus keyword search matches terms, phrases and phrase prefixes')
		}
		if (everyTerm) {
			if (!(text instanceof StringLit)) throw Unsupported.of("operator 'and' with a non-constant query")
			where.add((text as StringLit).value.trim.split('\\s+').map['TEXT_MATCH(' + field + ', ' + Py.str(it) + ')'].join(' and '))
		}
	}

	/**
	 * The lexical highlighter of a keyword search, or null without a 'highlight' clause (MAPPING.md note 12): every named field
	 * marks the terms of every query text. The fields are analyzed VARCHAR fields (MilvusSchema.textMatched gives them
	 * enable_analyzer and enable_match).
	 */
	def private Make highlighter(VectorCollection collection, List<Field> fields, List<Expr> texts) {
		if (fields.empty) return null
		for (field : fields) {
			if (!(field instanceof PayloadField) || !#['VARCHAR'].contains(schema.scalarType((field as PayloadField).type))) {
				throw Unsupported.of(HIGHLIGHT_NOT_TEXT)
			}
		}
		make('Highlight', kw('fields', texts(fields.map[ModelUtil.fieldName(it)]), 'texts', items(texts)))
	}

	def private List<Stmt> search(EObject query, VectorCollection collection, VectorField field, List<Stmt> prelude, Expr data,
		String metric, MilvusFilter where, BoostBlock boost, Make highlight) {
		val shapes = shapesOf(query)
		val nativeScore = written(query, 'scoreForm') && feature(query, 'scoreForm') == EScoreForm.NATIVE
		val knobs = new LinkedHashMap<String, Expr>
		val hits = kw('results', new Code.Ref('results'), 'metric', text(metric), 'primary_key', text(primaryKey(collection)))
		sourceKey(hits, collection)
		if (nativeScore) hits.put('native', flag(true))
		if (shapes !== null) hits.put('exact', flag(true))
		if (shapes === null) bounds(feature(query, 'bounds') as ScoreBounds, metric, nativeScore, knobs, hits)
		if (shapes === null) integers(hits, collection, MilvusShapes.HIT_KEY)
		val args = kw(
			'collection_name', text(collection.name),
			'data', items(#[data]),
			'anns_field', text(ModelUtil.fieldName(field)),
			'limit', if (shapes === null) num((feature(query, 'topK') as Integer).doubleValue) else MilvusShapes.window(shapes)
		)
		if (!where.empty) args.put('filter', where.code)
		args.put('output_fields', fetched(shapes, collection, outputFields(collection, query, true)))
		if (highlight !== null) {
			args.put('highlighter', runtime('lexical_highlighter', highlight.args))
			val names = (highlight.args.get('fields') as Code.Items).items.map[(it as Code.Text).value]
			hits.put('highlight', texts(names))
			val shown = MilvusShapes.names(args.get('output_fields'))
			val hidden = names.filter[!shown.contains(it)].toList
			if (!hidden.empty) hits.put('hidden', texts(hidden))
		}
		tuning(feature(query, 'params') as SearchParams, schema.indexType(field, ModelUtil.servingIndex(collection, field)), knobs, args)
		val searchParams = kw('metric_type', text(metric))
		if (shapes === null && written(query, 'offset')) searchParams.put('offset', num((feature(query, 'offset') as Integer).doubleValue))
		if (!knobs.empty) searchParams.put('params', entries(knobs))
		args.put('search_params', searchParams)
		partitionNames(args, collection, query)
		val groupBy = feature(query, 'groupBy') as FieldPath
		val nativeGroups = shapes === null && groupBy !== null
		if (nativeGroups) {
			args.put('group_by_field', text(MilvusFilter.path(groupBy)))
			if (written(query, 'groupSize')) args.put('group_size', num((feature(query, 'groupSize') as Integer).doubleValue))
		}
		if (groupBy !== null) groupLimit(query as QueryMethod, shapes)
		consistency(args, query)
		if (shapes === null && boost !== null) args.put('ranker', ranker(boost))
		extensions(args, query)
		val List<Stmt> result = newArrayList
		result += prelude
		val rows = if (nativeGroups) grouped(args, collection, groupBy, runtime('hits', hits)) else runtime('hits', hits)
		result += new Code.Let('results', client('search', args))
		result += new Code.Return(shaped(shapes, collection, metric, MilvusShapes.HIT_KEY, rows))
		result
	}

	/**
	 * The shared result-shape module for a statement that writes a clause it applies (MilvusShapes.moduled, MAPPING.md note 6),
	 * else null: the statement keeps its native mapping.
	 */
	def private ShapeSpec shapesOf(EObject query) {
		if (MilvusShapes.moduled(query as QueryMethod)) ShapeSpec.of(query as QueryMethod) else null
	}

	/**
	 * The INT64 fields and arrays of INT64 of the collection on the native path (MAPPING.md note 11): the
	 * Node SDK returns 64-bit integers as text, so the TypeScript runtime turns safe integers into numbers and keeps larger
	 * ones as text; the Python and Java printers drop the argument (MilvusPrinter.withoutIntegers). The key is left out: the
	 * drivers adapt INT64 keys themselves, and a program's keys print as before.
	 */
	def private void integers(Entries args, VectorCollection collection, String keyName) {
		val names = MilvusShapes.integers(collection, if (keyName.empty) primaryKey(collection) else keyName).filter[it != keyName].toList
		if (!names.empty) args.put('integers', texts(names))
	}

	/** The output fields a statement requests: its own, and with the module the fields and the stored vectors the module reads. */
	def private Expr fetched(ShapeSpec shapes, VectorCollection collection, Expr output) {
		if (shapes === null) output else texts(MilvusShapes.fetched(shapes, collection, MilvusShapes.names(output)))
	}

	/**
	 * rt.shape over the candidate window (MAPPING.md note 6): the hits or rows of the statement, the spec, and the stored
	 * vectors the candidates carry; without the module the candidates themselves. The diversity field's metric is its index's.
	 */
	def private Expr shaped(ShapeSpec shapes, VectorCollection collection, String metric, String keyField, Expr candidates) {
		if (shapes === null) return candidates
		val diversity = shapes.diversityField
		var milvusMetric = metric
		if (diversity !== null) {
			val diversityField = ModelUtil.vectorFields(collection).findFirst[candidate | ModelUtil.fieldName(candidate) == diversity]
			milvusMetric = schema.metric(collection, diversityField, ModelUtil.vectorIndex(collection, diversityField))
		}
		runtime('shape', kw('candidates', candidates, 'spec', MilvusShapes.spec(shapes, collection, keyField, milvusMetric),
			'vectors', texts(MilvusShapes.carried(shapes, collection))))
	}

	def dispatch List<Stmt> body(HybridSearch it) {
		reject(it, 'asOf', 'cursor', 'withTotal', 'explain', 'bounds', 'params')
		if (reranker !== null) throw Unsupported.of("the 'rerank' clause; " + NO_MODELS)
		val shapes = shapesOf(it)
		val List<Stmt> prelude = newArrayList
		val List<Expr> requests = newArrayList
		val weights = legWeights(it)
		val window = topK + (if (written(it, 'offset')) offset else 0)
		val List<Expr> texts = newArrayList
		var Make pass = null
		var index = 0
		for (leg : legs) {
			index = index + 1
			val where = scopedFilter(collection, filter, namespace, tenant)
			switch leg {
				VectorLeg: {
					reject(leg, 'exact')
					val field = searchField(collection, leg.vectorField)
					val data = queryData(leg.input ?: input, collection, field, 'query_vector_' + index, prelude)
					where.where(leg.filter)
					val metric = if (written(leg, 'metric')) schema.metricName(leg.metric) else schema.metric(collection, field, ModelUtil.vectorIndex(collection, field))
					val knobs = new LinkedHashMap<String, Expr>
					if (leg.bounds !== null && written(leg.bounds, 'max')) throw Unsupported.of(LEG_MAX)
					bounds(leg.bounds, metric, false, knobs, entries)
					val unused = entries
					tuning(leg.params, schema.indexType(field, ModelUtil.servingIndex(collection, field)), knobs, unused)
					if (unused.has('timeout')) throw Unsupported.of('per-leg timeouts')
					knobs.putAll(schema.extValues(leg))
					requests += request(data, field, metric, knobs, leg.legLimit, written(leg, 'legLimit'), window, where)
					if (pass === null && ((data as Make).args.get('kind') as Code.Text).value == 'dense') {
						pass = make('Pass', kw('field', text(ModelUtil.fieldName(field)), 'vector', (data as Make).args.get('value'), 'metric', text(metric)))
					}
				}
				KeywordLeg: {
					reject(leg, 'minShouldMatch')
					val text = leg.input ?: input
					if (text === null || text.kind != EQueryInputMode.TEXT) throw Unsupported.of('keyword leg without text input')
					val function = bm25Function(collection, leg.searchFields.map[it.field])
					where.where(leg.filter)
					textMatch(where, ModelUtil.fieldName(if (leg.searchFields.empty) function.inputs.head else leg.searchFields.head.field), text.value,
						if (written(leg, 'textQueryType')) leg.textQueryType else ETextQueryType.MATCH, written(leg, 'matchOperator') && leg.matchOperator == EMatchOperator.AND, null)
					requests += request(vector('text', Literals.of(text.value)), function.outputs.head as VectorField, 'BM25',
						new LinkedHashMap, leg.legLimit, written(leg, 'legLimit'), window, where)
					texts += Literals.of(text.value)
				}
			}
		}
		val args = kw(
			'collection_name', text(collection.name),
			'reqs', items(requests),
			'ranker', fusion(it, weights),
			'limit', if (shapes === null) num(topK) else MilvusShapes.window(shapes),
			'output_fields', fetched(shapes, collection, outputFields(collection, it, true))
		)
		if (shapes === null && written(it, 'offset')) args.put('offset', num(offset))
		val nativeGroups = shapes === null && groupBy !== null
		if (nativeGroups) {
			args.put('group_by_field', text(MilvusFilter.path(groupBy)))
			if (written(it, 'groupSize')) args.put('group_size', num(groupSize))
		}
		if (groupBy !== null) groupLimit(it, shapes)
		partitionNames(args, collection, it)
		consistency(args, it)
		extensions(args, it)
		val List<Stmt> result = newArrayList
		val hits = kw('results', new Code.Ref('results'), 'metric', text('FUSED'), 'native', flag(true), 'primary_key', text(primaryKey(collection)))
		sourceKey(hits, collection)
		if (shapes !== null) hits.put('exact', flag(true))
		if (shapes === null) integers(hits, collection, MilvusShapes.HIT_KEY)
		val fused = highlighted(it, texts, pass, runtime('hits', hits))
		val rows = if (nativeGroups) grouped(args, collection, groupBy, fused) else fused
		result += prelude
		result += new Code.Let('results', client('hybrid_search', args))
		result += new Code.Return(shaped(shapes, collection, 'FUSED', MilvusShapes.HIT_KEY, rows))
		result
	}

	/** Reports from which records a grouped search forms its groups (MAPPING.md note 18). */
	def private void groupLimit(QueryMethod query, ShapeSpec shapes) {
		val groups = GroupWindow.groups(query)
		if (shapes !== null) GroupWindow.nearest(query, 10 * groups)
		else GroupWindow.report(query, 'a Milvus server ends its index scan once it has the groups, so a group may hold fewer hits than its size, and Milvus Lite forms the groups from the nearest '
			+ Math.max(3 * GroupWindow.hits(query), 10 * groups) + ' records')
	}

	/**
	 * The groups of a native group-by. Milvus returns the hits of every group in one list, so the runtime collects them by the
	 * value of the group field; the search fetches that field, and the hits drop it when the output does not name it.
	 */
	def private Expr grouped(Entries args, VectorCollection collection, FieldPath groupBy, Expr hits) {
		val List<String> path = newArrayList
		if (groupBy.rawPath !== null) path += groupBy.rawPath.split('\\.')
		else {
			path += ModelUtil.fieldName(groupBy.field)
			path += groupBy.subFields.map[ModelUtil.fieldName(it)]
		}
		val field = path.head
		val result = kw('hits', hits, 'path', texts(if (field == primaryKey(collection)) #[MilvusShapes.HIT_KEY] else path))
		val fetched = MilvusShapes.names(args.get('output_fields'))
		if (!fetched.contains(field)) {
			args.put('output_fields', texts((fetched + #[field]).toList))
			result.put('hidden', flag(true))
		}
		runtime('grouped', result)
	}

	/**
	 * The fused hits with the fragments of the 'highlight' clause (MAPPING.md note 12): a hybrid request has no highlighter,
	 * so rt.highlight_hits searches the dense field of the first dense vector leg once more, filtered to the fused keys, with
	 * the query texts of the keyword legs.
	 */
	def private Expr highlighted(HybridSearch search, List<Expr> texts, Make pass, Expr fused) {
		if (search.highlighted.empty) return fused
		keyedLookup(search.collection, "the 'highlight' clause of a hybrid search (its highlight pass filters the fused hits by key)")
		if (texts.empty) throw Unsupported.of(HIGHLIGHT_WITHOUT_TEXT)
		if (pass === null) throw Unsupported.of(HIGHLIGHT_WITHOUT_VECTOR_LEG)
		val marker = highlighter(search.collection, search.highlighted, texts)
		val args = kw('collection_name', text(search.collection.name), 'rows', fused, 'primary_key', text(primaryKey(search.collection)))
		args.entries.putAll(pass.args.entries)
		args.entries.putAll(marker.args.entries)
		runtime('highlight_hits', args)
	}

	def private Make request(Expr data, VectorField field, String metric, Map<String, Expr> knobs, int legLimit, boolean limited,
		int window, MilvusFilter where) {
		val param = kw('metric_type', text(metric))
		if (!knobs.empty) param.put('params', entries(knobs))
		val args = kw(
			'data', items(#[data]),
			'anns_field', text(ModelUtil.fieldName(field)),
			'param', param,
			'limit', num(if (limited) legLimit else window)
		)
		if (!where.empty) args.put('expr', where.code)
		make('AnnRequest', args)
	}

	def private Make fusion(HybridSearch search, List<Double> weights) {
		val kind = if (written(search, 'fusion')) search.fusion else EFusionType.RRF
		switch kind {
			case RRF: {
				val args = kw('strategy', text('rrf'))
				if (written(search, 'fusionConstant')) args.put('k', num(search.fusionConstant))
				make('Ranker', args)
			}
			default: {
				val args = kw('strategy', text('weighted'), 'weights', items(weights.map[num(it)]))
				if (kind == EFusionType.RELATIVE_SCORE) {
					args.put('norm_score', flag(true))
					Concealments.concealed(search, 'fusion', 'Milvus normalizes each leg score by its arctangent, not by the least and the greatest score of the leg')
				}
				make('Ranker', args)
			}
		}
	}

	/** The weights of the legs: alpha for the first and the rest for the second, the written weights, or 1 each. */
	def private List<Double> legWeights(HybridSearch search) {
		val weighted = search.legs.filter[leg | written(leg, 'weight')].size
		if (!written(search, 'fusion') || search.fusion == EFusionType.RRF) {
			if (weighted > 0 || written(search, 'alpha')) throw Unsupported.of('leg weights or alpha with rrf fusion, which is unweighted')
			return search.legs.map[1.0].toList
		}
		if (written(search, 'alpha')) {
			if (search.legs.size != 2 || !(search.legs.head instanceof VectorLeg) || weighted > 0) {
				throw Unsupported.of('alpha on other than one vector leg followed by one other leg without weights')
			}
			return #[search.alpha, BigDecimal.ONE.subtract(BigDecimal.valueOf(search.alpha)).doubleValue]
		}
		if (weighted == 0) return search.legs.map[1.0].toList
		if (weighted != search.legs.size) throw Unsupported.of('weights on some hybrid legs only')
		search.legs.map[leg | feature(leg, 'weight') as Double].toList
	}

	def dispatch List<Stmt> body(RecommendSearch it) {
		keyedLookup(collection, 'a recommend search (it reads its examples by key)')
		reject(it, 'asOf', 'cursor', 'withTotal', 'explain', 'prefetches')
		if (!highlighted.empty) throw Unsupported.of(HIGHLIGHT_WITHOUT_TEXT)
		if (reranker !== null) throw Unsupported.of(RERANK_WITHOUT_TEXT)
		val field = searchField(collection, vectorField)
		val examples = kw('positives', items(positives.map[MilvusNumbers.of(it)]))
		if (!negatives.empty) examples.put('negatives', items(negatives.map[MilvusNumbers.of(it)]))
		val args = kw('collection_name', text((lookupCollection ?: collection).name), 'field', text(ModelUtil.fieldName(field)))
		args.entries.putAll(examples.entries)
		val where = scopedFilter(collection, filter, namespace, tenant)
		if ((positives + negatives).exists[!(it instanceof ListLit)]) {
			where.add(primaryKey(collection) + ' not in ' + where.placeholder('examples', runtime('example_ids', examples)))
		}
		val List<Stmt> prelude = newArrayList(new Code.Let('query_vector', runtime('recommend_vector', args)) as Stmt)
		search(it, collection, field, prelude, vector(denseKind(field), new Code.Ref('query_vector')), 
			schema.metric(collection, field, ModelUtil.vectorIndex(collection, field)), where, boost, null)
	}

	def dispatch List<Stmt> body(GetById it) {
		reject(it, 'asOf')
		val args = kw('collection_name', text(collection.name), 'ids', items(ids.map[MilvusNumbers.of(it)]),
			'output_fields', outputFields(collection, it, collection.external !== null))
		partitionNames(args, collection, it)
		consistency(args, it)
		integers(args, collection, sourceKeyName(collection))
		sourceKey(args, collection)
		#[new Code.Return(runtime('get_rows', args))]
	}

	def dispatch List<Stmt> body(Count it) {
		reject(it, 'asOf')
		val where = scopedFilter(collection, filter, namespace, tenant)
		val args = kw('collection_name', text(collection.name))
		if (!where.empty) args.put('filter', where.code)
		partitionNames(args, collection, it)
		consistency(args, it)
		#[new Code.Return(runtime('count', args))]
	}

	def dispatch List<Stmt> body(Scroll it) {
		reject(it, 'cursor', 'sliceIndex', 'asOf')
		val shapes = shapesOf(it)
		val where = scopedFilter(collection, filter, namespace, tenant)
		val args = kw('collection_name', text(collection.name))
		if (!where.empty) args.put('filter', where.code)
		args.put('output_fields', fetched(shapes, collection, outputFields(collection, it, collection.external !== null)))
		if (shapes === null && written(it, 'scrollLimit')) args.put('limit', num(scrollLimit))
		if (shapes === null && written(it, 'offset')) args.put('offset', num(offset))
		partitionNames(args, collection, it)
		consistency(args, it)
		sourceKey(args, collection)
		if (shapes === null) integers(args, collection, sourceKeyName(collection))
		#[new Code.Return(shaped(shapes, collection, null, primaryKey(collection), runtime('scroll', args)))]
	}

	/**
	 * An exact sample of n records: the runtime reads the matching primary keys and draws n uniformly (or takes the first
	 * n in key order). Milvus RANDOM_SAMPLE(ratio) keeps an approximate fraction, not a count.
	 */
	def dispatch List<Stmt> body(Sample it) {
		keyedLookup(collection, 'a sample (it draws keys)')
		reject(it, 'asOf')
		val where = scopedFilter(collection, filter, namespace, tenant)
		val args = kw('collection_name', text(collection.name), 'primary_key', text(primaryKey(collection)), 'size', num(sampleSize))
		if (written(it, 'method') && method == ESampleMethod.FIRST) args.put('first', flag(true))
		if (!where.empty) args.put('filter', where.code)
		args.put('output_fields', outputFields(collection, it))
		partitionNames(args, collection, it)
		consistency(args, it)
		integers(args, collection, primaryKey(collection))
		#[new Code.Return(runtime('sample_rows', args))]
	}

	def dispatch List<Stmt> body(GenerativeSearch it) {
		throw Unsupported.of('generative search; ' + NO_GENERATION)
	}

	def dispatch List<Stmt> body(DistanceMatrix it) {
		keyedLookup(collection, 'a distance matrix (it reads records by key)')
		reject(it, 'asOf')
		val field = searchField(collection, vectorField)
		val where = scopedFilter(collection, filter, namespace, tenant)
		val args = kw('collection_name', text(collection.name), 'field', text(ModelUtil.fieldName(field)),
			'metric', text(schema.metric(collection, field, ModelUtil.vectorIndex(collection, field))),
			'primary_key', text(primaryKey(collection)))
		if (written(it, 'sampleSize')) args.put('sample', num(sampleSize))
		if (written(it, 'matrixLimit')) args.put('limit', num(matrixLimit))
		if (!where.empty) args.put('filter', where.code)
		consistency(args, it)
		#[new Code.Return(runtime('distance_matrix', args))]
	}

	def dispatch List<Stmt> body(BatchQuery it) {
		val List<Expr> calls = newArrayList
		val owner = current
		var index = 0
		for (query : queries) {
			val name = owner + '_query_' + index
			current = name
			helpers += new Program.Method(name, ModelUtil.parameterNames(query), body(query), newArrayList, newArrayList, true)
			calls += self(name)
			index = index + 1
		}
		current = owner
		#[new Code.Return(items(calls))]
	}

	def dispatch List<Stmt> body(Method it) {
		throw Unsupported.of(NOT_MAPPED + eClass.name)
	}

	// ---------------------------------------------------------------- helpers

	def private static Stmt run(Expr expr) {
		new Code.Run(expr)
	}

	def private static Make vector(String kind, Expr value) {
		make('Vector', kw('kind', text(kind), 'value', value))
	}

	def private static String denseKind(VectorField field) {
		switch field.type {
			case SPARSE_FLOAT_VECTOR: 'sparse'
			case BINARY_VECTOR: 'binary'
			default: 'dense'
		}
	}

	/** Raises for the first written clause, with the reason Milvus cannot express it. */
	def private void reject(EObject statement, String... features) {
		for (feature : features) {
			if (written(statement, feature)) {
				val clause = "the '" + (CLAUSES.get(feature) ?: feature) + "' clause"
				val reason = REASONS.get(feature)
				throw Unsupported.of(clause + (if (reason === null) '' else '; ' + reason))
			}
		}
	}

	def private Object feature(EObject object, String name) {
		val feature = object.eClass.getEStructuralFeature(name)
		if (feature === null) null else object.eGet(feature)
	}

	def private VectorField searchField(VectorCollection collection, VectorField explicit) {
		if (explicit !== null) return explicit
		val candidates = ModelUtil.vectorFields(collection).filter[
			val function = ModelUtil.producingFunction(collection, it)
			function === null || function.type != EFunctionType.BM25
		].toList
		if (candidates.size != 1) throw Unsupported.of("choosing among several vector fields; add 'using <field>'")
		candidates.head
	}

	def private Function bm25Function(VectorCollection collection, List<Field> fields) {
		if (fields.size > 1) throw Unsupported.of('a keyword search over several fields; a Milvus BM25 search reads the one sparse field that a bm25 function writes for one text field. Search one field, or fuse one keyword leg per field in a hybrid search')
		val function = collection.functions.findFirst[type == EFunctionType.BM25 && (fields.empty || inputs.exists[fields.contains(it)])]
		if (function === null) throw Unsupported.of('keyword search without a bm25 function on the searched fields')
		function
	}

	def private Expr queryData(QueryInput input, VectorCollection collection, VectorField field, String variable, List<Stmt> prelude) {
		if (input === null) throw Unsupported.of('a vector query without input')
		switch input.kind {
			case VECTOR: vector(denseKind(field), Literals.of(input.value))
			case SPARSE_VECTOR: vector('sparse', Literals.of(input.value))
			case TEXT: {
				if (ModelUtil.producingFunction(collection, field) === null) {
					throw Unsupported.of('text input for ' + ModelUtil.fieldName(field) + ', which has no server-side embedding or bm25 function')
				}
				vector('text', Literals.of(input.value))
			}
			case ID: {
				val source = input.lookupCollection ?: collection
				prelude += new Code.Let(variable, runtime('lookup_vector', kw('collection_name', text(source.name),
					'field', text(ModelUtil.fieldName(field)), 'id', MilvusNumbers.of(input.value))))
				vector(denseKind(field), new Code.Ref(variable))
			}
			default: throw Unsupported.of(input.kind.literal + ' query input')
		}
	}

	/**
	 * Score bounds (MAPPING.md note 20). The bound that cuts the end of the ranking goes to the server as radius, which leaves out the
	 * hits that equal it, so it is one binary32 step wider. The bound that cuts the start is applied by the runtime: the server
	 * would apply it before limit and offset, and other records would move up.
	 */
	def private void bounds(ScoreBounds bounds, String metric, boolean nativeScore, Map<String, Expr> knobs, Entries hits) {
		if (bounds === null) return;
		val hasMin = written(bounds, 'min')
		val hasMax = written(bounds, 'max')
		if (#['COSINE', 'IP', 'BM25'].contains(metric)) {
			if (hasMin) knobs.put('radius', num(Math.nextDown(bounds.min as float)))
			if (hasMax) hits.put('max_score', num(bounds.max))
		} else if (nativeScore) {
			if (hasMax) knobs.put('radius', num(Math.nextUp(bounds.max as float)))
			if (hasMin) hits.put('min_score', num(bounds.min))
		} else {
			if (hasMin) knobs.put('radius', num(Math.nextUp(distance(metric, bounds.min) as float)))
			if (hasMax) hits.put('max_score', num(bounds.max))
		}
	}

	def private double distance(String metric, double similarity) {
		switch metric {
			case 'L2': {
				if (similarity > 0) throw Unsupported.of('a positive similarity bound on euclidean distance')
				similarity * similarity
			}
			case 'HAMMING': -similarity
			case 'JACCARD': 1 - similarity
			default: similarity
		}
	}

	def private void tuning(SearchParams params, String indexType, Map<String, Expr> knobs, Entries args) {
		if (params === null) return;
		if (written(params, 'targetRecall')) {
			throw Unsupported.of('target-recall: Milvus exposes no query-time recall target')
		}
		if (written(params, 'candidatePool')) {
			val key = if (indexType.startsWith('HNSW')) 'ef' else if (indexType == 'DISKANN') 'search_list' else if (indexType == 'GPU_CAGRA') 'itopk_size' else null
			if (key === null) Concealments.text(notes, params, 'candidatePool', 'candidates for index type ' + indexType + ', which has no candidate pool (Milvus has ef for HNSW, search_list for DISKANN, itopk_size for GPU_CAGRA)') else knobs.put(key, num(params.candidatePool))
		}
		if (written(params, 'probes')) {
			if (indexType.contains('IVF')) knobs.put('nprobe', num(params.probes)) else Concealments.text(notes, params, 'probes', 'probes for index type ' + indexType + ', which has no lists to probe (nprobe belongs to IVF indexes)')
		}
		if (written(params, 'timeoutMillis')) args.put('timeout', num(params.timeoutMillis / 1000.0))
		if (params.exhaustive && indexType != 'FLAT') throw Unsupported.of('exhaustive on a Milvus ' + indexType + ' index; a Milvus search is exact only on a FLAT index. Declare the vector index family flat, or omit exhaustive')
		Concealments.note(notes, params, 'a Milvus search takes no bound on visited vectors, no quantization refinement and no filter strategy per query', 'scanBudget', 'oversampling', 'rescore', 'filterStrategy')
		knobs.putAll(schema.extValues(params))
	}

	def private Make ranker(BoostBlock boost) {
		if (boost.functions.size != 1) throw Unsupported.of('boosting with several functions; a Milvus function score takes a single function')
		if (written(boost, 'combine') || written(boost, 'apply')) throw Unsupported.of('boost combine and apply modes' + PENDING)
		val function = boost.functions.head
		if (function.kind != EBoostKind.DECAY || function.target === null) throw Unsupported.of(function.kind.literal + ' boost functions' + PENDING)
		if (written(function, 'weight') || function.condition !== null) throw Unsupported.of('weighted or conditional decay boosts' + PENDING)
		val args = kw(
			'strategy', text('decay'),
			'name', text(function.name ?: 'decay'),
			'field', text(MilvusFilter.path(function.target)),
			'function', text(function.shape.literal),
			'origin', timeValue(function.origin),
			'scale', timeValue(function.scale)
		)
		if (function.decayOffset !== null) args.put('offset', timeValue(function.decayOffset))
		if (written(function, 'decayRate')) args.put('decay', num(function.decayRate))
		make('Ranker', args)
	}

	def private Expr timeValue(Literal literal) {
		if (literal instanceof NumberLit) Literals.of(literal) else runtime('time_value', kw('value', Literals.of(literal)))
	}

	def private Expr outputFields(VectorCollection collection, EObject query) {
		outputFields(collection, query, false)
	}

	/** Searches also request the primary key, which some SDKs omit from hits unless it is an output field. */
	def private Expr outputFields(VectorCollection collection, EObject query, boolean withKey) {
		val output = feature(query, 'output') as OutputSpec
		val excluded = (feature(query, 'excluded') ?: newArrayList) as List<Field>
		val withVectors = Boolean.TRUE == feature(query, 'withVectors')
		val List<String> names = newArrayList
		if (withKey) names += primaryKey(collection)
		if (output === null || output.allFields) {
			names += collection.fields.filter(PayloadField).filter[!excluded.contains(it)].map[name]
		} else {
			names += output.fields.filter[!excluded.contains(it)].map[ModelUtil.fieldName(it)]
		}
		if (withVectors) {
			names += ModelUtil.vectorFields(collection).filter[
				val function = ModelUtil.producingFunction(collection, it)
				!excluded.contains(it) && (function === null || function.type != EFunctionType.BM25)
			].map[ModelUtil.fieldName(it)]
		}
		texts(names.stream.distinct.toList)
	}

	def private MilvusFilter scopedFilter(VectorCollection collection, FilterBlock block, String namespace, Tenant tenant) {
		val where = new MilvusFilter().where(block)
		val key = ModelUtil.partitionKey(collection)
		val slice = tenant?.name ?: namespace
		if (slice !== null && key !== null) where.add(ModelUtil.fieldName(key) + ' == ' + Py.str(slice))
		where
	}

	def private void partitionNames(Entries args, VectorCollection collection, EObject query) {
		val partitions = (feature(query, 'partitions') ?: newArrayList) as List<Partition>
		val List<String> names = newArrayList
		names += partitions.map[name]
		val tenant = feature(query, 'tenant') as Tenant
		val slice = tenant?.name ?: feature(query, 'namespace') as String
		if (slice !== null && ModelUtil.partitionKey(collection) === null) names += slice
		if (!names.empty) args.put('partition_names', texts(names))
	}

	def private void partitionName(Entries args, VectorCollection collection, String namespace, Tenant tenant, Partition partition) {
		val slice = tenant?.name ?: namespace
		val key = ModelUtil.partitionKey(collection)
		if (partition !== null && key !== null) throw Unsupported.of('explicit partitions together with a partition key')
		if (partition !== null && slice !== null && key === null) throw Unsupported.of('a partition together with a tenant or namespace')
		if (partition !== null) args.put('partition_name', text(partition.name))
		else if (slice !== null && key === null) args.put('partition_name', text(slice))
	}

	def private void writeScope(Entries args, VectorCollection collection, String namespace, Tenant tenant, Partition partition) {
		val key = ModelUtil.partitionKey(collection)
		val slice = tenant?.name ?: namespace
		if (slice !== null && key !== null) {
			args.put('defaults', entries(#{ModelUtil.fieldName(key) -> text(slice)}))
			partitionName(args, collection, null, null, partition)
		} else {
			partitionName(args, collection, namespace, tenant, partition)
		}
	}

	def private void consistency(Entries args, EObject query) {
		if (written(query, 'consistency')) args.put('consistency_level', schema.consistency(feature(query, 'consistency') as EConsistencyLevel))
	}

	def private void extensions(Entries args, EObject host) {
		val values = schema.extValues(host)
		if (!values.empty) args.put('extensions', entries(values))
	}

	def private Expr rows(RecordSource source) {
		switch source {
			FileSource: runtime('read_records', kw('location', text(source.location)))
			InlineRecords: items(source.records.map[record(it)])
			ParamSource: Literals.of(source.param)
		}
	}

	def private Expr record(RecordLiteral record) {
		val result = entries
		for (entry : record.entries) result.put(ModelUtil.fieldName(entry.field), MilvusNumbers.of(entry.value))
		result
	}

	def private String primaryKey(VectorCollection collection) {
		ModelUtil.fieldName(collection.primaryKey)
	}

	/**
	 * The key name that integers() leaves out: the primary key, whose values the drivers adapt; on a collection derived from
	 * an external source none (the empty name), as its key is a source-backed field that Milvus does not key by.
	 */
	def private String sourceKeyName(VectorCollection collection) {
		if (collection.external === null) primaryKey(collection) else ''
	}

	def private VectorField vectorFieldOf(VectorIndex index) {
		index.field ?: EcoreUtil2.getContainerOfType(index, VectorField)
	}

	def private VectorCollection indexCollection(Index index) {
		val owner = ModelUtil.owningCollection(index)
		if (owner !== null) return owner
		val field = switch index {
			VectorIndex: index.field
			PayloadIndex: index.target.field
		}
		val collection = if (field === null) null else ModelUtil.owningCollection(field)
		if (collection === null) throw Unsupported.of('an index whose field belongs to no collection')
		collection
	}

	def private String defaultDatabase() {
		EcoreUtil2.getAllContentsOfType(script, Connection).map[databaseName].filterNull.head ?: 'default'
	}
}
