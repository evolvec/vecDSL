package org.ftn.vecDSL.generator.milvus;

import com.google.common.collect.Iterables;
import java.math.BigDecimal;
import java.util.ArrayList;
import java.util.Arrays;
import java.util.Collections;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.Objects;
import java.util.Set;
import org.eclipse.emf.common.util.EList;
import org.eclipse.emf.ecore.EObject;
import org.eclipse.emf.ecore.EStructuralFeature;
import org.eclipse.xtext.EcoreUtil2;
import org.eclipse.xtext.xbase.lib.CollectionLiterals;
import org.eclipse.xtext.xbase.lib.Conversions;
import org.eclipse.xtext.xbase.lib.Exceptions;
import org.eclipse.xtext.xbase.lib.Functions.Function1;
import org.eclipse.xtext.xbase.lib.IterableExtensions;
import org.eclipse.xtext.xbase.lib.ListExtensions;
import org.eclipse.xtext.xbase.lib.Pair;
import org.eclipse.xtext.xbase.lib.XbaseGenerated;
import org.ftn.vecDSL.generator.Concealments;
import org.ftn.vecDSL.generator.Refusals;
import org.ftn.vecDSL.generator.code.Code;
import org.ftn.vecDSL.generator.code.Literals;
import org.ftn.vecDSL.generator.code.Program;
import org.ftn.vecDSL.generator.common.Admission;
import org.ftn.vecDSL.generator.common.GroupWindow;
import org.ftn.vecDSL.generator.common.Py;
import org.ftn.vecDSL.generator.common.ShapeSpec;
import org.ftn.vecDSL.generator.common.Unsupported;
import org.ftn.vecDSL.util.ModelUtil;
import org.ftn.vecDSL.vecDSL.AddAliasOp;
import org.ftn.vecDSL.vecDSL.AddFieldOp;
import org.ftn.vecDSL.vecDSL.AddFunctionOp;
import org.ftn.vecDSL.vecDSL.Alias;
import org.ftn.vecDSL.vecDSL.Alter;
import org.ftn.vecDSL.vecDSL.AlterOperation;
import org.ftn.vecDSL.vecDSL.Analyzer;
import org.ftn.vecDSL.vecDSL.AnalyzerFilter;
import org.ftn.vecDSL.vecDSL.AuthConfig;
import org.ftn.vecDSL.vecDSL.AwaitIndex;
import org.ftn.vecDSL.vecDSL.BackupSchedule;
import org.ftn.vecDSL.vecDSL.BatchQuery;
import org.ftn.vecDSL.vecDSL.BoostBlock;
import org.ftn.vecDSL.vecDSL.BoostFunction;
import org.ftn.vecDSL.vecDSL.BulkImport;
import org.ftn.vecDSL.vecDSL.Clone;
import org.ftn.vecDSL.vecDSL.Cluster;
import org.ftn.vecDSL.vecDSL.ClusterLimit;
import org.ftn.vecDSL.vecDSL.CollectionLimit;
import org.ftn.vecDSL.vecDSL.Compact;
import org.ftn.vecDSL.vecDSL.Concept;
import org.ftn.vecDSL.vecDSL.Connection;
import org.ftn.vecDSL.vecDSL.Count;
import org.ftn.vecDSL.vecDSL.Create;
import org.ftn.vecDSL.vecDSL.Database;
import org.ftn.vecDSL.vecDSL.DdlMethod;
import org.ftn.vecDSL.vecDSL.Delete;
import org.ftn.vecDSL.vecDSL.Describe;
import org.ftn.vecDSL.vecDSL.DistanceMatrix;
import org.ftn.vecDSL.vecDSL.Drop;
import org.ftn.vecDSL.vecDSL.DropFieldOp;
import org.ftn.vecDSL.vecDSL.DropFunctionOp;
import org.ftn.vecDSL.vecDSL.DropSnapshot;
import org.ftn.vecDSL.vecDSL.EAuthType;
import org.ftn.vecDSL.vecDSL.EBoostKind;
import org.ftn.vecDSL.vecDSL.ECloneMode;
import org.ftn.vecDSL.vecDSL.ECollectionProperty;
import org.ftn.vecDSL.vecDSL.EConflictPolicy;
import org.ftn.vecDSL.vecDSL.EConsistencyLevel;
import org.ftn.vecDSL.vecDSL.EFieldLimit;
import org.ftn.vecDSL.vecDSL.EFunctionType;
import org.ftn.vecDSL.vecDSL.EFusionType;
import org.ftn.vecDSL.vecDSL.EImportFormat;
import org.ftn.vecDSL.vecDSL.EListKind;
import org.ftn.vecDSL.vecDSL.EMatchOperator;
import org.ftn.vecDSL.vecDSL.EPayloadIndexKind;
import org.ftn.vecDSL.vecDSL.EQueryInputMode;
import org.ftn.vecDSL.vecDSL.ESampleMethod;
import org.ftn.vecDSL.vecDSL.EScoreForm;
import org.ftn.vecDSL.vecDSL.ESnapshotScope;
import org.ftn.vecDSL.vecDSL.ETextQueryType;
import org.ftn.vecDSL.vecDSL.EVectorDType;
import org.ftn.vecDSL.vecDSL.ElementScope;
import org.ftn.vecDSL.vecDSL.EmbeddingMigration;
import org.ftn.vecDSL.vecDSL.EmbeddingModel;
import org.ftn.vecDSL.vecDSL.ExternalSource;
import org.ftn.vecDSL.vecDSL.Field;
import org.ftn.vecDSL.vecDSL.FieldLimit;
import org.ftn.vecDSL.vecDSL.FieldPath;
import org.ftn.vecDSL.vecDSL.FileResource;
import org.ftn.vecDSL.vecDSL.FileSource;
import org.ftn.vecDSL.vecDSL.FilterBlock;
import org.ftn.vecDSL.vecDSL.Flush;
import org.ftn.vecDSL.vecDSL.Function;
import org.ftn.vecDSL.vecDSL.GenerativeModel;
import org.ftn.vecDSL.vecDSL.GenerativeSearch;
import org.ftn.vecDSL.vecDSL.GetById;
import org.ftn.vecDSL.vecDSL.HybridLeg;
import org.ftn.vecDSL.vecDSL.HybridSearch;
import org.ftn.vecDSL.vecDSL.Index;
import org.ftn.vecDSL.vecDSL.InlineRecords;
import org.ftn.vecDSL.vecDSL.Insert;
import org.ftn.vecDSL.vecDSL.KeywordLeg;
import org.ftn.vecDSL.vecDSL.KeywordSearch;
import org.ftn.vecDSL.vecDSL.ListLit;
import org.ftn.vecDSL.vecDSL.ListObjects;
import org.ftn.vecDSL.vecDSL.Literal;
import org.ftn.vecDSL.vecDSL.Load;
import org.ftn.vecDSL.vecDSL.Method;
import org.ftn.vecDSL.vecDSL.MetricsConfig;
import org.ftn.vecDSL.vecDSL.Namespace;
import org.ftn.vecDSL.vecDSL.NumberLit;
import org.ftn.vecDSL.vecDSL.OutputSpec;
import org.ftn.vecDSL.vecDSL.ParamSource;
import org.ftn.vecDSL.vecDSL.Partition;
import org.ftn.vecDSL.vecDSL.PayloadField;
import org.ftn.vecDSL.vecDSL.PayloadIndex;
import org.ftn.vecDSL.vecDSL.Quantization;
import org.ftn.vecDSL.vecDSL.QueryInput;
import org.ftn.vecDSL.vecDSL.QueryMethod;
import org.ftn.vecDSL.vecDSL.RebuildIndex;
import org.ftn.vecDSL.vecDSL.RecommendSearch;
import org.ftn.vecDSL.vecDSL.RecordEntry;
import org.ftn.vecDSL.vecDSL.RecordLiteral;
import org.ftn.vecDSL.vecDSL.RecordSource;
import org.ftn.vecDSL.vecDSL.RefreshExternal;
import org.ftn.vecDSL.vecDSL.Release;
import org.ftn.vecDSL.vecDSL.RenameFieldOp;
import org.ftn.vecDSL.vecDSL.ReplicationConfig;
import org.ftn.vecDSL.vecDSL.Reranker;
import org.ftn.vecDSL.vecDSL.Restore;
import org.ftn.vecDSL.vecDSL.RoleBinding;
import org.ftn.vecDSL.vecDSL.Sample;
import org.ftn.vecDSL.vecDSL.ScoreBounds;
import org.ftn.vecDSL.vecDSL.Script;
import org.ftn.vecDSL.vecDSL.Scroll;
import org.ftn.vecDSL.vecDSL.SearchFieldRef;
import org.ftn.vecDSL.vecDSL.SearchParams;
import org.ftn.vecDSL.vecDSL.SetPropertyOp;
import org.ftn.vecDSL.vecDSL.ShardConfig;
import org.ftn.vecDSL.vecDSL.Snapshot;
import org.ftn.vecDSL.vecDSL.StorageConfig;
import org.ftn.vecDSL.vecDSL.StringLit;
import org.ftn.vecDSL.vecDSL.SwapAlias;
import org.ftn.vecDSL.vecDSL.Tenant;
import org.ftn.vecDSL.vecDSL.Transaction;
import org.ftn.vecDSL.vecDSL.Truncate;
import org.ftn.vecDSL.vecDSL.Update;
import org.ftn.vecDSL.vecDSL.Upsert;
import org.ftn.vecDSL.vecDSL.VectorCollection;
import org.ftn.vecDSL.vecDSL.VectorDatabase;
import org.ftn.vecDSL.vecDSL.VectorField;
import org.ftn.vecDSL.vecDSL.VectorIndex;
import org.ftn.vecDSL.vecDSL.VectorLeg;
import org.ftn.vecDSL.vecDSL.VectorSearch;

/**
 * Maps each vecDSL statement to Milvus operations in the host-language-neutral code model. Operation and
 * argument names follow pymilvus MilvusClient; composite behaviour (insert conflict handling, partial
 * updates, score normalization, recommendation vectors) is delegated to the per-language runtime module.
 */
@SuppressWarnings("all")
public class MilvusStatements {
  private static final Admission ADMISSION = new Admission(Admission.Key.ID_IN_HITS, true);

  /**
   * Message of the guard that only an unmapped vecDSL class reaches; MilvusCoverageTest asserts it never fires.
   */
  public static final String NOT_MAPPED = "not mapped for Milvus: ";

  private static final String PENDING = " is not generated for Milvus by vecDSL 2.0; leave it out, or run the program on a target that generates it";

  private static final String METRICS = "metrics configuration; Milvus exports Prometheus metrics on port 9091 and configures them in milvus.yaml";

  private static final String CLUSTER_LIMITS = "cluster limits; Milvus sets them for the whole server in milvus.yaml (rootCoord.maxDatabaseNum, quotaAndLimits.limits.maxCollectionNum)";

  private static final String REPLICATION = "a stored replication factor; Milvus sets the replica count per load request (replica_number)";

  private static final String NO_GENERATION = "Milvus has no generation API (its functions are BM25, text embedding, rerank, MinHash and molecular fingerprints)";

  private static final String GENERATION = ("generative models; " + MilvusStatements.NO_GENERATION);

  private static final Set<String> IMPORT_SCHEMES = Collections.<String>unmodifiableSet(CollectionLiterals.<String>newHashSet("s3", "minio", "gs", "gcs", "az", "azure"));

  private static final Set<EImportFormat> IMPORT_FORMATS = Collections.<EImportFormat>unmodifiableSet(CollectionLiterals.<EImportFormat>newHashSet(EImportFormat.JSON, EImportFormat.PARQUET, EImportFormat.NUMPY, EImportFormat.CSV));

  private static final String NO_MODEL_OBJECTS = "; Milvus has no model objects: providers are configured in milvus.yaml and used through collection functions";

  private static final Map<String, String> CLAUSES = Collections.<String, String>unmodifiableMap(CollectionLiterals.<String, String>newHashMap(Pair.<String, String>of("elementScope", "within"), Pair.<String, String>of("asOf", "as-of"), Pair.<String, String>of("cursor", "cursor"), Pair.<String, String>of("withTotal", "with-total"), Pair.<String, String>of("explain", "explain"), Pair.<String, String>of("mmr", "mmr"), Pair.<String, String>of("reranker", "rerank"), Pair.<String, String>of("highlighted", "highlight"), Pair.<String, String>of("sortClauses", "sort"), Pair.<String, String>of("aggregations", "aggregate"), Pair.<String, String>of("prefetches", "prefetch"), Pair.<String, String>of("offset", "offset"), Pair.<String, String>of("groupBy", "group-by"), Pair.<String, String>of("sliceIndex", "slice"), Pair.<String, String>of("fuzziness", "fuzziness"), Pair.<String, String>of("minShouldMatch", "min-should-match"), Pair.<String, String>of("exact", "exact"), Pair.<String, String>of("boost", "boost"), Pair.<String, String>of("bounds", "bounds"), Pair.<String, String>of("params", "params"), Pair.<String, String>of("queryModel", "model"), Pair.<String, String>of("consistency", "consistency")));

  /**
   * Why Milvus cannot express a query clause.
   */
  private static final Map<String, String> REASONS = Collections.<String, String>unmodifiableMap(CollectionLiterals.<String, String>newHashMap(Pair.<String, String>of("asOf", "Milvus reads only the current state of a collection"), Pair.<String, String>of("cursor", "Milvus pages searches by offset and scrolls by primary key, not by an opaque cursor"), Pair.<String, String>of("explain", "Milvus returns no score explanation"), Pair.<String, String>of("withTotal", "Milvus returns no total hit count with search results"), Pair.<String, String>of("fuzziness", "Milvus BM25 has no fuzzy matching"), Pair.<String, String>of("minShouldMatch", "Milvus BM25 has no minimum-should-match"), Pair.<String, String>of("exact", "Milvus has no per-query exact search (a FLAT index is always exhaustive)"), Pair.<String, String>of("sliceIndex", "Milvus has no parallel scroll slices"), Pair.<String, String>of("prefetches", "Milvus runs multi-stage retrieval only as hybrid search legs"), Pair.<String, String>of("bounds", "Milvus bounds hybrid results only per leg"), Pair.<String, String>of("params", "Milvus takes search parameters per hybrid leg"), Pair.<String, String>of("queryModel", "Milvus embeds query text with the collection\'s text embedding function")));

  /**
   * An upper bound of a leg, which the server would apply before the leg's limit.
   */
  public static final String LEG_MAX = "an upper similarity bound on a hybrid leg; Milvus applies it before the limit of the leg, so the leg would hold other records. Leave the upper bound out, or run the leg as a search of its own";

  /**
   * Models are configured on the Milvus server and called there; a generated program deploys none (bucket E).
   */
  public static final String NO_MODELS = "Milvus embeds text and reranks hits through external model providers configured on the server (text_embedding functions, model rankers), and a generated program deploys no models";

  /**
   * A Milvus model ranker scores each hit against query text (FunctionScore queries); a vector or recommend search has none.
   */
  public static final String RERANK_WITHOUT_TEXT = "the \'rerank\' clause on a search without query text; a Milvus model ranker scores each hit against the query text";

  /**
   * RestoreExternalSnapshot reads the metadata URI that ExportSnapshot returns (MAPPING.md note 10).
   */
  public static final String RESTORE_LOCATION = "restoring from a location; Milvus restores an exported snapshot from the metadata URI its export returned, whose path holds the collection and snapshot ids (snapshotstorage.GetSnapshotPaths), not from a location and a snapshot name";

  /**
   * No Milvus operation removes an exported snapshot (MAPPING.md note 10).
   */
  public static final String DROP_LOCATION = "dropping a snapshot at a location; Milvus drops snapshots it holds (DropSnapshot) and has no operation that removes an exported copy from external storage";

  /**
   * The Milvus lexical highlighter marks the terms of a text query.
   */
  public static final String HIGHLIGHT_WITHOUT_TEXT = "the \'highlight\' clause on a search without text; the Milvus highlighter marks the terms of a text query";

  /**
   * Why 'collapse' of a 'within' clause has no Milvus mapping (MAPPING.md note 14).
   */
  public static final String NO_ELEMENT_SCORES = "the \'collapse\' of a \'within\' clause; collapse combines element scores, and the elements of an array of structs carry no vector this search can name (\'using\' names fields of the collection), while multi-vector fields have no Milvus mapping";

  /**
   * The highlight pass of a hybrid search searches a dense field of its vector legs (MAPPING.md note 12).
   */
  public static final String HIGHLIGHT_WITHOUT_VECTOR_LEG = "the \'highlight\' clause on a hybrid search without a vector leg; Milvus hybrid requests take no highlighter, and the highlight pass over the fused hits searches the dense field of a vector leg";

  /**
   * The Milvus lexical highlighter analyzes the text of VARCHAR fields (MAPPING.md note 12).
   */
  public static final String HIGHLIGHT_NOT_TEXT = "highlighting a field that is not varchar or text; the Milvus lexical highlighter marks terms in analyzed VARCHAR fields";

  /**
   * Milvus external collections are read-only (MAPPING.md note 15).
   */
  public static final String READ_ONLY = ", which is derived from an external source; Milvus external collections are read-only (no insert, upsert, delete, import or compaction): change the source files, then refresh the collection";

  /**
   * Milvus keys the records of an external collection by a virtual primary key (MAPPING.md note 15).
   */
  public static final String VIRTUAL_KEY = ", which is derived from an external source; Milvus keys its records by a virtual primary key, and the runtime maps the declared key for search, get, scroll and count only: select the records with get or with a filter on the key";

  /**
   * Milvus collection privileges and built-in privilege groups (pkg/util/constant.go, v3.0.4), accepted as written.
   */
  public static final Set<String> MILVUS_PRIVILEGES = Collections.<String>unmodifiableSet(CollectionLiterals.<String>newHashSet("CollectionReadOnly", "CollectionReadWrite", "CollectionAdmin", "Query", "Search", "IndexDetail", "GetFlushState", "GetLoadState", "GetLoadingProgress", "HasPartition", "ShowPartitions", "DescribeCollection", "DescribeAlias", "GetStatistics", "ListAliases", "GetImportProgress", "ListImport", "DescribeSnapshot", "ListSnapshots", "Load", "Release", "Insert", "Delete", "Upsert", "Import", "Flush", "Compaction", "LoadBalance", "CreateIndex", "DropIndex", "CreatePartition", "DropPartition", "AddCollectionField", "AlterCollectionSchema", "RefreshExternalCollection", "CreateSnapshot", "DropSnapshot", "CreateAlias", "DropAlias", "RestoreSnapshot"));

  /**
   * The portable privilege names: the Milvus privileges the runtime's calls need (MAPPING.md note 16). A write reads
   * too, because the runtime looks up existing keys before an insert, reads the records an update merges and selects the
   * keys a filtered delete removes.
   */
  public static final Map<String, List<String>> PRIVILEGES = Collections.<String, List<String>>unmodifiableMap(CollectionLiterals.<String, List<String>>newHashMap(Pair.<String, List<String>>of("read", Collections.<String>unmodifiableList(CollectionLiterals.<String>newArrayList("CollectionReadOnly"))), Pair.<String, List<String>>of("select", Collections.<String>unmodifiableList(CollectionLiterals.<String>newArrayList("Query"))), Pair.<String, List<String>>of("query", Collections.<String>unmodifiableList(CollectionLiterals.<String>newArrayList("Query"))), Pair.<String, List<String>>of("search", Collections.<String>unmodifiableList(CollectionLiterals.<String>newArrayList("Search"))), Pair.<String, List<String>>of("insert", Collections.<String>unmodifiableList(CollectionLiterals.<String>newArrayList("Insert", "Query"))), Pair.<String, List<String>>of("update", Collections.<String>unmodifiableList(CollectionLiterals.<String>newArrayList("Upsert", "Query"))), Pair.<String, List<String>>of("delete", Collections.<String>unmodifiableList(CollectionLiterals.<String>newArrayList("Delete", "Query"))), Pair.<String, List<String>>of("write", Collections.<String>unmodifiableList(CollectionLiterals.<String>newArrayList("Insert", "Upsert", "Delete", "Query"))), Pair.<String, List<String>>of("admin", Collections.<String>unmodifiableList(CollectionLiterals.<String>newArrayList("CollectionAdmin"))), Pair.<String, List<String>>of("all", Collections.<String>unmodifiableList(CollectionLiterals.<String>newArrayList("CollectionAdmin")))));

  private final Script script;

  private final List<String> notes = CollectionLiterals.<String>newArrayList();

  private final MilvusSchema schema = new MilvusSchema(this.notes);

  private final List<Program.Method> helpers = CollectionLiterals.<Program.Method>newArrayList();

  private String current;

  public MilvusStatements(final Script script) {
    this.script = script;
  }

  /**
   * The method for one statement, followed by helper methods it calls (batch queries).
   */
  public List<Program.Method> methods(final Method statement, final String name) {
    List<Program.Method> _xblockexpression = null;
    {
      this.notes.clear();
      this.helpers.clear();
      this.current = name;
      List<Code.Stmt> _xtrycatchfinallyexpression = null;
      try {
        List<Code.Stmt> _xblockexpression_1 = null;
        {
          MilvusStatements.ADMISSION.check(statement);
          MilvusNumbers.check(statement);
          _xblockexpression_1 = this.body(statement);
        }
        _xtrycatchfinallyexpression = _xblockexpression_1;
      } catch (final Throwable _t) {
        if (_t instanceof Unsupported) {
          final Unsupported e = (Unsupported)_t;
          ArrayList<Code.Stmt> _xblockexpression_2 = null;
          {
            this.helpers.clear();
            Refusals.refused(statement, e.getMessage());
            String _message = e.getMessage();
            Code.Fail _fail = new Code.Fail(_message);
            _xblockexpression_2 = CollectionLiterals.<Code.Stmt>newArrayList(((Code.Stmt) _fail));
          }
          _xtrycatchfinallyexpression = _xblockexpression_2;
        } else {
          throw Exceptions.sneakyThrow(_t);
        }
      }
      final List<Code.Stmt> body = _xtrycatchfinallyexpression;
      final List<Program.Method> result = CollectionLiterals.<Program.Method>newArrayList();
      List<String> _parameterNames = ModelUtil.parameterNames(statement);
      List<String> _list = this.notes.stream().distinct().toList();
      ArrayList<String> _newArrayList = CollectionLiterals.<String>newArrayList();
      Program.Method _method = new Program.Method(name, _parameterNames, body, _list, _newArrayList, false);
      result.add(_method);
      Iterables.<Program.Method>addAll(result, this.helpers);
      Refusals.owns(statement, result);
      _xblockexpression = result;
    }
    return _xblockexpression;
  }

  protected List<Code.Stmt> _body(final Create it) {
    List<Code.Stmt> _xblockexpression = null;
    {
      final List<Code.Stmt> result = CollectionLiterals.<Code.Stmt>newArrayList();
      Concept _elvis = null;
      Concept _definition = it.getDefinition();
      if (_definition != null) {
        _elvis = _definition;
      } else {
        Concept _target = it.getTarget();
        _elvis = _target;
      }
      List<Code.Stmt> _define = this.define(_elvis, it.isIfNotExists());
      Iterables.<Code.Stmt>addAll(result, _define);
      EList<DdlMethod> _nested = it.getNested();
      for (final DdlMethod statement : _nested) {
        List<Code.Stmt> _body = this.body(statement);
        Iterables.<Code.Stmt>addAll(result, _body);
      }
      _xblockexpression = result;
    }
    return _xblockexpression;
  }

  public List<Code.Stmt> define(final Concept concept, final boolean ifNotExists) {
    List<Code.Stmt> _xblockexpression = null;
    {
      final List<Code.Stmt> result = CollectionLiterals.<Code.Stmt>newArrayList();
      boolean _matched = false;
      if (concept instanceof VectorCollection) {
        _matched=true;
        List<Code.Stmt> _createCollection = this.schema.createCollection(((VectorCollection)concept), ifNotExists);
        Iterables.<Code.Stmt>addAll(result, _createCollection);
      }
      if (!_matched) {
        if (concept instanceof Connection) {
          _matched=true;
        }
      }
      if (!_matched) {
        if (concept instanceof VectorDatabase) {
          _matched=true;
          MetricsConfig _metrics = ((VectorDatabase)concept).getMetrics();
          boolean _tripleNotEquals = (_metrics != null);
          if (_tripleNotEquals) {
            throw Unsupported.of(MilvusStatements.METRICS);
          }
          EList<Cluster> _clusters = ((VectorDatabase)concept).getClusters();
          for (final Cluster cluster : _clusters) {
            List<Code.Stmt> _define = this.define(cluster, ifNotExists);
            Iterables.<Code.Stmt>addAll(result, _define);
          }
          EList<Database> _databases = ((VectorDatabase)concept).getDatabases();
          for (final Database database : _databases) {
            List<Code.Stmt> _define_1 = this.define(database, ifNotExists);
            Iterables.<Code.Stmt>addAll(result, _define_1);
          }
          AuthConfig _auth = ((VectorDatabase)concept).getAuth();
          boolean _tripleNotEquals_1 = (_auth != null);
          if (_tripleNotEquals_1) {
            List<Code.Stmt> _define_2 = this.define(((VectorDatabase)concept).getAuth(), ifNotExists);
            Iterables.<Code.Stmt>addAll(result, _define_2);
          }
        }
      }
      if (!_matched) {
        if (concept instanceof Cluster) {
          _matched=true;
          boolean _isEmpty = ((Cluster)concept).getLimits().isEmpty();
          boolean _not = (!_isEmpty);
          if (_not) {
            throw Unsupported.of(MilvusStatements.CLUSTER_LIMITS);
          }
          ReplicationConfig _replication = ((Cluster)concept).getReplication();
          boolean _tripleNotEquals = (_replication != null);
          if (_tripleNotEquals) {
            throw Unsupported.of(MilvusStatements.REPLICATION);
          }
          EList<VectorCollection> _collections = ((Cluster)concept).getCollections();
          for (final VectorCollection collection : _collections) {
            List<Code.Stmt> _createCollection = this.schema.createCollection(collection, ifNotExists);
            Iterables.<Code.Stmt>addAll(result, _createCollection);
          }
        }
      }
      if (!_matched) {
        if (concept instanceof Database) {
          _matched=true;
          List<Code.Stmt> _database = this.database(((Database)concept), ifNotExists);
          Iterables.<Code.Stmt>addAll(result, _database);
        }
      }
      if (!_matched) {
        if (concept instanceof Alias) {
          _matched=true;
          Code.Stmt _run = MilvusStatements.run(Code.client("create_alias", MilvusSchema.kw("collection_name", Code.text(((Alias)concept).getCollection().getName()), "alias", Code.text(((Alias)concept).getName()))));
          result.add(_run);
        }
      }
      if (!_matched) {
        if (concept instanceof VectorIndex) {
          _matched=true;
          final VectorCollection collection = this.indexCollection(((Index)concept));
          final VectorField field = this.vectorFieldOf(((VectorIndex)concept));
          final Code.Make index = this.schema.vectorIndex(collection, field, ((VectorIndex)concept));
          VectorIndex _vectorIndex = ModelUtil.vectorIndex(collection, field);
          boolean _tripleEquals = (_vectorIndex == null);
          if (_tripleEquals) {
            List<Code.Stmt> _replaceIndex = this.replaceIndex(collection, ModelUtil.fieldName(field), index);
            Iterables.<Code.Stmt>addAll(result, _replaceIndex);
          } else {
            Code.Stmt _createIndex = this.createIndex(collection, index);
            result.add(_createIndex);
          }
        }
      }
      if (!_matched) {
        if (concept instanceof PayloadIndex) {
          _matched=true;
          EPayloadIndexKind _kind = ((PayloadIndex)concept).getKind();
          boolean _equals = Objects.equals(_kind, EPayloadIndexKind.FULL_TEXT);
          if (_equals) {
            throw Unsupported.of("a full_text payload index on an existing field; Milvus enables text match only when it creates a field");
          }
          Code.Stmt _createIndex = this.createIndex(this.indexCollection(((Index)concept)), this.schema.payloadIndex(((PayloadIndex)concept)));
          result.add(_createIndex);
        }
      }
      if (!_matched) {
        if (concept instanceof VectorField) {
          _matched=true;
          List<Code.Stmt> _addField = this.addField(this.member(concept, "a vector field"), ((Field)concept));
          Iterables.<Code.Stmt>addAll(result, _addField);
        }
      }
      if (!_matched) {
        if (concept instanceof PayloadField) {
          _matched=true;
          List<Code.Stmt> _addField = this.addField(this.member(concept, "a field"), ((Field)concept));
          Iterables.<Code.Stmt>addAll(result, _addField);
        }
      }
      if (!_matched) {
        if (concept instanceof Partition) {
          _matched=true;
          List<Code.Stmt> _createPartition = this.createPartition(this.member(concept, "a partition"), ((Partition)concept).getName(), ifNotExists);
          Iterables.<Code.Stmt>addAll(result, _createPartition);
        }
      }
      if (!_matched) {
        if (concept instanceof Tenant) {
          _matched=true;
          List<Code.Stmt> _createSlice = this.createSlice(this.member(concept, "a tenant"), ((Tenant)concept).getName(), ifNotExists);
          Iterables.<Code.Stmt>addAll(result, _createSlice);
        }
      }
      if (!_matched) {
        if (concept instanceof Namespace) {
          _matched=true;
          List<Code.Stmt> _createSlice = this.createSlice(this.member(concept, "a namespace"), ((Namespace)concept).getKey(), ifNotExists);
          Iterables.<Code.Stmt>addAll(result, _createSlice);
        }
      }
      if (!_matched) {
        if (concept instanceof Function) {
          _matched=true;
          Code.Stmt _run = MilvusStatements.run(Code.client("add_collection_function", MilvusSchema.kw("collection_name", Code.text(this.member(concept, "a function").getName()), 
            "function", this.schema.function(((Function)concept)))));
          result.add(_run);
        }
      }
      if (!_matched) {
        if (concept instanceof FileResource) {
          _matched=true;
          String _path = ((FileResource)concept).getPath();
          boolean _tripleEquals = (_path == null);
          if (_tripleEquals) {
            throw Unsupported.of("a file resource without a path; Milvus registers a file resource by its object storage path");
          }
          Code.Stmt _run = MilvusStatements.run(Code.runtime("add_file_resource", MilvusSchema.kw("name", Code.text(((FileResource)concept).getName()), "path", Code.text(((FileResource)concept).getPath()))));
          result.add(_run);
        }
      }
      if (!_matched) {
        if (concept instanceof Analyzer) {
          _matched=true;
          Code.Call _runtime = Code.runtime("check_analyzer", MilvusSchema.kw("analyzer_params", this.schema.analyzerParams(((Analyzer)concept))));
          Code.Return _return = new Code.Return(_runtime);
          result.add(_return);
        }
      }
      if (!_matched) {
        if (concept instanceof AnalyzerFilter) {
          _matched=true;
          final Analyzer analyzer = EcoreUtil2.<Analyzer>getContainerOfType(concept, Analyzer.class);
          if ((analyzer == null)) {
            throw Unsupported.of("an analyzer filter outside an analyzer; Milvus applies token filters inside an analyzer definition");
          }
          Code.Call _runtime = Code.runtime("check_analyzer", MilvusSchema.kw("analyzer_params", this.schema.analyzerParams(analyzer)));
          Code.Return _return = new Code.Return(_runtime);
          result.add(_return);
        }
      }
      if (!_matched) {
        if (concept instanceof FieldLimit) {
          _matched=true;
          List<Code.Stmt> _fieldLimit = this.fieldLimit(((FieldLimit)concept));
          Iterables.<Code.Stmt>addAll(result, _fieldLimit);
        }
      }
      if (!_matched) {
        if (concept instanceof EmbeddingModel) {
          _matched=true;
          throw Unsupported.of(("embedding models" + MilvusStatements.NO_MODEL_OBJECTS));
        }
      }
      if (!_matched) {
        if (concept instanceof GenerativeModel) {
          _matched=true;
          throw Unsupported.of(MilvusStatements.GENERATION);
        }
      }
      if (!_matched) {
        if (concept instanceof Reranker) {
          _matched=true;
          throw Unsupported.of((("rerankers" + MilvusStatements.NO_MODEL_OBJECTS) + " and per-search rankers"));
        }
      }
      if (!_matched) {
        if (concept instanceof Quantization) {
          _matched=true;
          throw Unsupported.of("quantization outside a vector index; Milvus sets quantization through the index type of a vector index");
        }
      }
      if (!_matched) {
        if (concept instanceof ReplicationConfig) {
          _matched=true;
          throw Unsupported.of(MilvusStatements.REPLICATION);
        }
      }
      if (!_matched) {
        if (concept instanceof ShardConfig) {
          _matched=true;
          throw Unsupported.of("sharding for an existing collection; Milvus fixes shards_num when it creates a collection");
        }
      }
      if (!_matched) {
        if (concept instanceof StorageConfig) {
          _matched=true;
          throw Unsupported.of("storage settings as an object; Milvus sets mmap per collection, field or index, and storage for the whole server");
        }
      }
      if (!_matched) {
        if (concept instanceof AuthConfig) {
          _matched=true;
          List<Code.Stmt> _authentication = this.authentication(((AuthConfig)concept), ifNotExists);
          Iterables.<Code.Stmt>addAll(result, _authentication);
        }
      }
      if (!_matched) {
        if (concept instanceof RoleBinding) {
          _matched=true;
          List<Code.Stmt> _createRole = this.createRole(((RoleBinding)concept), ifNotExists);
          Iterables.<Code.Stmt>addAll(result, _createRole);
        }
      }
      if (!_matched) {
        if (concept instanceof MetricsConfig) {
          _matched=true;
          throw Unsupported.of(MilvusStatements.METRICS);
        }
      }
      if (!_matched) {
        if (concept instanceof BackupSchedule) {
          _matched=true;
          throw Unsupported.of("backup schedules; Milvus creates snapshots only on request");
        }
      }
      if (!_matched) {
        if (concept instanceof ClusterLimit) {
          _matched=true;
          throw Unsupported.of(MilvusStatements.CLUSTER_LIMITS);
        }
      }
      if (!_matched) {
        if (concept instanceof CollectionLimit) {
          _matched=true;
          throw Unsupported.of("collection limits; Milvus sets them for the whole server in milvus.yaml (proxy.maxFieldNum, proxy.maxShardNum, proxy.maxDimension, rootCoord.maxPartitionNum)");
        }
      }
      if (!_matched) {
        String _name = concept.eClass().getName();
        String _plus = (MilvusStatements.NOT_MAPPED + _name);
        throw Unsupported.of(_plus);
      }
      _xblockexpression = result;
    }
    return _xblockexpression;
  }

  /**
   * The collection of a member concept: its container, or the collection of the enclosing create. Milvus creates fields,
   * partitions, tenants and functions only inside a collection.
   */
  private VectorCollection member(final EObject concept, final String what) {
    final VectorCollection direct = ModelUtil.owningCollection(concept);
    if ((direct != null)) {
      return direct;
    }
    final Create statement = EcoreUtil2.<Create>getContainerOfType(concept, Create.class);
    EObject _xifexpression = null;
    if ((statement == null)) {
      _xifexpression = null;
    } else {
      _xifexpression = statement.eContainer();
    }
    final EObject outer = _xifexpression;
    if ((outer instanceof Create)) {
      Concept _elvis = null;
      Concept _definition = ((Create) outer).getDefinition();
      if (_definition != null) {
        _elvis = _definition;
      } else {
        Concept _target = ((Create) outer).getTarget();
        _elvis = _target;
      }
      final Concept enclosing = _elvis;
      if ((enclosing instanceof VectorCollection)) {
        return ((VectorCollection) enclosing);
      }
    }
    throw Unsupported.of((what + " outside a collection; Milvus creates it only inside a collection"));
  }

  /**
   * A tenant or namespace: a value of the partition key when the collection declares one, otherwise a partition.
   */
  private List<Code.Stmt> createSlice(final VectorCollection collection, final String slice, final boolean ifNotExists) {
    List<Code.Stmt> _xblockexpression = null;
    {
      Field _partitionKey = ModelUtil.partitionKey(collection);
      boolean _tripleNotEquals = (_partitionKey != null);
      if (_tripleNotEquals) {
        return CollectionLiterals.<Code.Stmt>newArrayList();
      }
      _xblockexpression = this.createPartition(collection, slice, ifNotExists);
    }
    return _xblockexpression;
  }

  private List<Code.Stmt> createPartition(final VectorCollection collection, final String partition, final boolean ifNotExists) {
    ArrayList<Code.Stmt> _xblockexpression = null;
    {
      final Code.Entries args = MilvusSchema.kw("collection_name", Code.text(collection.getName()), "partition_name", Code.text(partition));
      final Code.Stmt create = MilvusStatements.run(Code.client("create_partition", args));
      if ((!ifNotExists)) {
        return CollectionLiterals.<Code.Stmt>newArrayList(create);
      }
      Code.Call _runtime = Code.runtime("has_partition", args);
      Code.When _when = new Code.When(_runtime, true, Collections.<Code.Stmt>unmodifiableList(CollectionLiterals.<Code.Stmt>newArrayList(create)));
      _xblockexpression = CollectionLiterals.<Code.Stmt>newArrayList(((Code.Stmt) _when));
    }
    return _xblockexpression;
  }

  /**
   * Users and roles (MAPPING.md note 17): the roles are created with their privileges; username_password inside a
   * deployment whose connection names a user creates that user with the password its variable holds and grants it the
   * roles; otherwise (none, token, or no user named) the client authenticates with the program connection's credentials
   * (a user:password token) and nothing more is created.
   */
  private List<Code.Stmt> authentication(final AuthConfig auth, final boolean ifNotExists) {
    List<Code.Stmt> _xblockexpression = null;
    {
      EAuthType _type = auth.getType();
      if (_type != null) {
        switch (_type) {
          case API_KEY:
            throw Unsupported.of("api_key authentication; a self-hosted Milvus authenticates users by name and password (a user:password token), and API keys are a Zilliz Cloud feature");
          case MTLS:
            throw Unsupported.of("mtls authentication; Milvus configures mutual TLS for the whole server in milvus.yaml (common.security.tlsMode 2 with tls.serverPemPath, tls.serverKeyPath and tls.caPemPath), and a client needs three certificate files that the clause cannot name");
          case SSO:
            throw Unsupported.of("sso authentication; Milvus authenticates users by name and password only");
          default:
            break;
        }
      } else {
      }
      Literal _token = auth.getToken();
      if ((_token instanceof StringLit)) {
        throw Unsupported.of("a secret written in the script; read it from an environment variable with env(...)");
      }
      String _certificatePath = auth.getCertificatePath();
      boolean _tripleNotEquals = (_certificatePath != null);
      if (_tripleNotEquals) {
        throw Unsupported.of("client certificates; Milvus configures TLS for the whole server in milvus.yaml (tls.*)");
      }
      if (((auth.getCmekKeyId() != null) || auth.isFieldEncryption())) {
        throw Unsupported.of("customer-managed keys and field encryption; Milvus configures encryption at rest for the whole server, not per program");
      }
      boolean _isAuditLog = auth.isAuditLog();
      if (_isAuditLog) {
        throw Unsupported.of("audit logs; Milvus writes proxy access logs that milvus.yaml configures (proxy.accessLog), not per program");
      }
      final List<Code.Stmt> result = CollectionLiterals.<Code.Stmt>newArrayList();
      EList<RoleBinding> _roles = auth.getRoles();
      for (final RoleBinding binding : _roles) {
        List<Code.Stmt> _createRole = this.createRole(binding, ifNotExists);
        Iterables.<Code.Stmt>addAll(result, _createRole);
      }
      VectorDatabase _containerOfType = EcoreUtil2.<VectorDatabase>getContainerOfType(auth, VectorDatabase.class);
      Connection _connection = null;
      if (_containerOfType!=null) {
        _connection=_containerOfType.getConnection();
      }
      final Connection connection = _connection;
      boolean _and = false;
      EAuthType _type_1 = auth.getType();
      boolean _equals = Objects.equals(_type_1, EAuthType.USERNAME_PASSWORD);
      if (!_equals) {
        _and = false;
      } else {
        String _username = null;
        if (connection!=null) {
          _username=connection.getUsername();
        }
        boolean _tripleNotEquals_1 = (_username != null);
        _and = _tripleNotEquals_1;
      }
      if (_and) {
        Literal _password = connection.getPassword();
        boolean _tripleEquals = (_password == null);
        if (_tripleEquals) {
          throw Unsupported.of("a user without a password; name the variable that holds it with \'password env(...)\' in the deployment\'s connection");
        }
        Literal _password_1 = connection.getPassword();
        if ((_password_1 instanceof StringLit)) {
          throw Unsupported.of("a secret written in the script; read it from an environment variable with env(...)");
        }
        final Function1<RoleBinding, String> _function = (RoleBinding it) -> {
          return it.getRoleName();
        };
        Code.Stmt _run = MilvusStatements.run(Code.runtime("create_user", MilvusSchema.kw("user_name", Code.text(connection.getUsername()), "password", Literals.of(connection.getPassword()), 
          "roles", Code.texts(ListExtensions.<RoleBinding, String>map(auth.getRoles(), _function)), "if_not_exists", Code.flag(ifNotExists))));
        result.add(_run);
      }
      _xblockexpression = result;
    }
    return _xblockexpression;
  }

  /**
   * Dropping the authentication settings removes what they created: the user, then the roles.
   */
  private List<Code.Stmt> dropAuthentication(final AuthConfig auth, final boolean ifExists) {
    List<Code.Stmt> _xblockexpression = null;
    {
      final List<Code.Stmt> result = CollectionLiterals.<Code.Stmt>newArrayList();
      VectorDatabase _containerOfType = EcoreUtil2.<VectorDatabase>getContainerOfType(auth, VectorDatabase.class);
      Connection _connection = null;
      if (_containerOfType!=null) {
        _connection=_containerOfType.getConnection();
      }
      final Connection connection = _connection;
      boolean _and = false;
      EAuthType _type = auth.getType();
      boolean _equals = Objects.equals(_type, EAuthType.USERNAME_PASSWORD);
      if (!_equals) {
        _and = false;
      } else {
        String _username = null;
        if (connection!=null) {
          _username=connection.getUsername();
        }
        boolean _tripleNotEquals = (_username != null);
        _and = _tripleNotEquals;
      }
      if (_and) {
        Code.Stmt _run = MilvusStatements.run(Code.runtime("drop_user", MilvusSchema.kw("user_name", Code.text(connection.getUsername()), "if_exists", Code.flag(ifExists))));
        result.add(_run);
      }
      EList<RoleBinding> _roles = auth.getRoles();
      for (final RoleBinding binding : _roles) {
        Code.Stmt _run_1 = MilvusStatements.run(Code.runtime("drop_role", MilvusSchema.kw("role_name", Code.text(binding.getRoleName()), "if_exists", Code.flag(ifExists))));
        result.add(_run_1);
      }
      _xblockexpression = result;
    }
    return _xblockexpression;
  }

  /**
   * A role and its privileges (MAPPING.md note 16): create_role, then grant_privilege_v2 per privilege on the collection
   * (or on every collection of the default database). Milvus enforces it only when authorization is enabled on the server.
   */
  private List<Code.Stmt> createRole(final RoleBinding binding, final boolean ifNotExists) {
    List<Code.Stmt> _xblockexpression = null;
    {
      String _xifexpression = null;
      VectorCollection _collection = binding.getCollection();
      boolean _tripleEquals = (_collection == null);
      if (_tripleEquals) {
        _xifexpression = "*";
      } else {
        _xifexpression = binding.getCollection().getName();
      }
      final String collection = _xifexpression;
      String _elvis = null;
      Database _containerOfType = EcoreUtil2.<Database>getContainerOfType(binding.getCollection(), Database.class);
      String _name = null;
      if (_containerOfType!=null) {
        _name=_containerOfType.getName();
      }
      if (_name != null) {
        _elvis = _name;
      } else {
        String _defaultDatabase = this.defaultDatabase();
        _elvis = _defaultDatabase;
      }
      final String database = _elvis;
      final List<String> granted = CollectionLiterals.<String>newArrayList();
      EList<String> _privileges = binding.getPrivileges();
      for (final String privilege : _privileges) {
        {
          List<String> _elvis_1 = null;
          List<String> _get = MilvusStatements.PRIVILEGES.get(privilege.toLowerCase());
          if (_get != null) {
            _elvis_1 = _get;
          } else {
            List<String> _xifexpression_1 = null;
            boolean _contains = MilvusStatements.MILVUS_PRIVILEGES.contains(privilege);
            if (_contains) {
              _xifexpression_1 = Collections.<String>unmodifiableList(CollectionLiterals.<String>newArrayList(privilege));
            } else {
              _xifexpression_1 = null;
            }
            _elvis_1 = _xifexpression_1;
          }
          final List<String> names = _elvis_1;
          if ((names == null)) {
            String _join = IterableExtensions.join(IterableExtensions.<String>sort(MilvusStatements.PRIVILEGES.keySet()), ", ");
            String _plus = ((("privilege \'" + privilege) + "\'; Milvus roles take ") + _join);
            String _plus_1 = (_plus + " or a Milvus collection privilege or privilege group (for example Search, Query, Insert, CollectionReadWrite)");
            throw Unsupported.of(_plus_1);
          }
          for (final String name : names) {
            boolean _contains_1 = granted.contains(name);
            boolean _not = (!_contains_1);
            if (_not) {
              granted.add(name);
            }
          }
        }
      }
      final List<Code.Expr> grants = CollectionLiterals.<Code.Expr>newArrayList();
      for (final String name : granted) {
        Code.Entries _kw = MilvusSchema.kw("privilege", Code.text(name), "collection_name", Code.text(collection), "db_name", Code.text(database));
        grants.add(_kw);
      }
      Code.Stmt _run = MilvusStatements.run(Code.runtime("create_role", MilvusSchema.kw("role_name", Code.text(binding.getRoleName()), "grants", Code.items(grants), "if_not_exists", Code.flag(ifNotExists))));
      _xblockexpression = Collections.<Code.Stmt>unmodifiableList(CollectionLiterals.<Code.Stmt>newArrayList(_run));
    }
    return _xblockexpression;
  }

  /**
   * Refuses a write to a collection derived from an external source (MAPPING.md note 15).
   */
  private void readOnly(final VectorCollection collection, final String what) {
    if (((collection != null) && (collection.getExternal() != null))) {
      String _name = collection.getName();
      String _plus = ((what + " to collection ") + _name);
      String _plus_1 = (_plus + MilvusStatements.READ_ONLY);
      throw Unsupported.of(_plus_1);
    }
  }

  /**
   * Refuses a statement that looks records up by Milvus's primary key on a collection derived from an external source.
   */
  private void keyedLookup(final VectorCollection collection, final String what) {
    ExternalSource _external = collection.getExternal();
    boolean _tripleNotEquals = (_external != null);
    if (_tripleNotEquals) {
      String _name = collection.getName();
      String _plus = ((what + " on collection ") + _name);
      String _plus_1 = (_plus + MilvusStatements.VIRTUAL_KEY);
      throw Unsupported.of(_plus_1);
    }
  }

  /**
   * On a collection derived from an external source the declared key is a source-backed field (MAPPING.md note 15).
   */
  private void sourceKey(final Code.Entries args, final VectorCollection collection) {
    ExternalSource _external = collection.getExternal();
    boolean _tripleNotEquals = (_external != null);
    if (_tripleNotEquals) {
      args.put("key_field", Code.text(this.primaryKey(collection)));
    }
  }

  /**
   * A field added to an existing collection: Milvus requires added fields to be nullable and vector fields to be indexed.
   */
  private List<Code.Stmt> addField(final VectorCollection collection, final Field field) {
    List<Code.Stmt> _xblockexpression = null;
    {
      final Code.Entries args = this.schema.fieldArgs(collection, field);
      args.put("nullable", Code.flag(true));
      final List<Code.Stmt> result = CollectionLiterals.<Code.Stmt>newArrayList();
      Code.Stmt _run = MilvusStatements.run(Code.client("add_collection_field", MilvusSchema.kw("collection_name", Code.text(collection.getName()), "field", Code.make("Field", args))));
      result.add(_run);
      if ((field instanceof VectorField)) {
        final VectorField vector = ((VectorField) field);
        Code.Stmt _createIndex = this.createIndex(collection, this.schema.vectorIndex(collection, vector, ModelUtil.vectorIndex(collection, vector)));
        result.add(_createIndex);
      }
      _xblockexpression = result;
    }
    return _xblockexpression;
  }

  private List<Code.Stmt> fieldLimit(final FieldLimit limit) {
    List<Code.Stmt> _xblockexpression = null;
    {
      final Field field = EcoreUtil2.<Field>getContainerOfType(limit, Field.class);
      if ((field == null)) {
        throw Unsupported.of("a field limit outside a field; Milvus stores limits as field parameters");
      }
      String _switchResult = null;
      EFieldLimit _type = limit.getType();
      if (_type != null) {
        switch (_type) {
          case ARRAY_LEN:
            _switchResult = "max_capacity";
            break;
          case MAX_SIZE:
            _switchResult = "max_length";
            break;
          case VECTOR_DIM:
            throw Unsupported.of("changing a vector dimension; Milvus fixes dim when it creates a field");
          default:
            break;
        }
      }
      final String key = _switchResult;
      final VectorCollection collection = this.member(field, "a field");
      Code.Num _num = Code.num(limit.getValue());
      Pair<String, Code.Num> _mappedTo = Pair.<String, Code.Num>of(key, _num);
      Code.Stmt _run = MilvusStatements.run(Code.runtime("alter_field", MilvusSchema.kw("collection_name", Code.text(collection.getName()), "field_name", Code.text(ModelUtil.fieldName(field)), 
        "field_params", Code.entries(Collections.<String, Code.Num>unmodifiableMap(CollectionLiterals.<String, Code.Num>newHashMap(_mappedTo))))));
      _xblockexpression = Collections.<Code.Stmt>unmodifiableList(CollectionLiterals.<Code.Stmt>newArrayList(_run));
    }
    return _xblockexpression;
  }

  private List<Code.Stmt> database(final Database database, final boolean ifNotExists) {
    List<Code.Stmt> _xblockexpression = null;
    {
      final Code.Text name = Code.text(database.getName());
      final Code.Stmt create = MilvusStatements.run(Code.client("create_database", MilvusSchema.kw("db_name", name)));
      final List<Code.Stmt> result = CollectionLiterals.<Code.Stmt>newArrayList();
      Code.Stmt _xifexpression = null;
      if (ifNotExists) {
        Code.Call _runtime = Code.runtime("has_database", MilvusSchema.kw("db_name", name));
        _xifexpression = new Code.When(_runtime, true, Collections.<Code.Stmt>unmodifiableList(CollectionLiterals.<Code.Stmt>newArrayList(create)));
      } else {
        _xifexpression = create;
      }
      result.add(_xifexpression);
      Code.Stmt _run = MilvusStatements.run(Code.client("use_database", MilvusSchema.kw("db_name", name)));
      result.add(_run);
      EList<VectorCollection> _collections = database.getCollections();
      for (final VectorCollection collection : _collections) {
        List<Code.Stmt> _createCollection = this.schema.createCollection(collection, ifNotExists);
        Iterables.<Code.Stmt>addAll(result, _createCollection);
      }
      Code.Stmt _run_1 = MilvusStatements.run(Code.client("use_database", MilvusSchema.kw("db_name", Code.text(this.defaultDatabase()))));
      result.add(_run_1);
      _xblockexpression = result;
    }
    return _xblockexpression;
  }

  /**
   * Milvus keeps one index per vector field, and drops it only from a released collection. A collection whose definition
   * names no index of a vector field gets an automatic one, named after the field.
   */
  private List<Code.Stmt> replaceIndex(final VectorCollection collection, final String previous, final Code.Make index) {
    List<Code.Stmt> _xblockexpression = null;
    {
      final Code.Text name = Code.text(collection.getName());
      Code.Stmt _run = MilvusStatements.run(Code.client("release_collection", MilvusSchema.kw("collection_name", name)));
      Code.Stmt _run_1 = MilvusStatements.run(Code.client("drop_index", MilvusSchema.kw("collection_name", name, "index_name", Code.text(previous))));
      Code.Stmt _createIndex = this.createIndex(collection, index);
      Code.Stmt _run_2 = MilvusStatements.run(Code.client("load_collection", MilvusSchema.kw("collection_name", name)));
      _xblockexpression = Collections.<Code.Stmt>unmodifiableList(CollectionLiterals.<Code.Stmt>newArrayList(_run, _run_1, _createIndex, _run_2));
    }
    return _xblockexpression;
  }

  private Code.Stmt createIndex(final VectorCollection collection, final Code.Make index) {
    return MilvusStatements.run(Code.client("create_index", MilvusSchema.kw("collection_name", Code.text(collection.getName()), "index_params", Code.items(Collections.<Code.Expr>unmodifiableList(CollectionLiterals.<Code.Expr>newArrayList(index))))));
  }

  protected List<Code.Stmt> _body(final Alter it) {
    List<Code.Stmt> _xblockexpression = null;
    {
      final Concept concept = it.getTarget();
      if ((!(concept instanceof VectorCollection))) {
        String _name = concept.eClass().getName();
        String _plus = ("altering a " + _name);
        String _plus_1 = (_plus + "; Milvus renames and evolves collections only");
        throw Unsupported.of(_plus_1);
      }
      final VectorCollection collection = ((VectorCollection) concept);
      final List<Code.Stmt> result = CollectionLiterals.<Code.Stmt>newArrayList();
      EList<AlterOperation> _operations = it.getOperations();
      for (final AlterOperation operation : _operations) {
        List<Code.Stmt> _alter = this.alter(collection, operation);
        Iterables.<Code.Stmt>addAll(result, _alter);
      }
      String _newName = it.getNewName();
      boolean _tripleNotEquals = (_newName != null);
      if (_tripleNotEquals) {
        Code.Stmt _run = MilvusStatements.run(Code.client("rename_collection", MilvusSchema.kw("old_name", Code.text(collection.getName()), "new_name", Code.text(it.getNewName()))));
        result.add(_run);
      }
      _xblockexpression = result;
    }
    return _xblockexpression;
  }

  private List<Code.Stmt> alter(final VectorCollection collection, final AlterOperation operation) {
    List<Code.Stmt> _xblockexpression = null;
    {
      final Code.Text name = Code.text(collection.getName());
      if ((operation instanceof AddFieldOp)) {
        this.readOnly(collection, "added fields");
      }
      List<Code.Stmt> _switchResult = null;
      boolean _matched = false;
      if (operation instanceof AddFieldOp) {
        _matched=true;
        _switchResult = this.addField(collection, ((AddFieldOp)operation).getNewField());
      }
      if (!_matched) {
        if (operation instanceof DropFieldOp) {
          _matched=true;
          Code.Stmt _run = MilvusStatements.run(Code.runtime("drop_field", MilvusSchema.kw("collection_name", name, "field_name", Code.text(ModelUtil.fieldName(((DropFieldOp)operation).getField())))));
          _switchResult = Collections.<Code.Stmt>unmodifiableList(CollectionLiterals.<Code.Stmt>newArrayList(_run));
        }
      }
      if (!_matched) {
        if (operation instanceof RenameFieldOp) {
          _matched=true;
          throw Unsupported.of("renaming a field; Milvus adds and drops fields but cannot rename them");
        }
      }
      if (!_matched) {
        if (operation instanceof SetPropertyOp) {
          _matched=true;
          Code.Stmt _run = MilvusStatements.run(Code.client("alter_collection_properties", MilvusSchema.kw("collection_name", name, "properties", this.propertyEntry(((SetPropertyOp)operation)))));
          _switchResult = Collections.<Code.Stmt>unmodifiableList(CollectionLiterals.<Code.Stmt>newArrayList(_run));
        }
      }
      if (!_matched) {
        if (operation instanceof AddAliasOp) {
          _matched=true;
          Code.Stmt _run = MilvusStatements.run(Code.client("create_alias", MilvusSchema.kw("collection_name", name, "alias", Code.text(((AddAliasOp)operation).getNewAlias().getName()))));
          _switchResult = Collections.<Code.Stmt>unmodifiableList(CollectionLiterals.<Code.Stmt>newArrayList(_run));
        }
      }
      if (!_matched) {
        if (operation instanceof AddFunctionOp) {
          _matched=true;
          Code.Stmt _run = MilvusStatements.run(Code.client("add_collection_function", MilvusSchema.kw("collection_name", name, "function", this.schema.function(((AddFunctionOp)operation).getNewFunction()))));
          _switchResult = Collections.<Code.Stmt>unmodifiableList(CollectionLiterals.<Code.Stmt>newArrayList(_run));
        }
      }
      if (!_matched) {
        if (operation instanceof DropFunctionOp) {
          _matched=true;
          Code.Stmt _run = MilvusStatements.run(Code.client("drop_collection_function", MilvusSchema.kw("collection_name", name, "function_name", Code.text(((DropFunctionOp)operation).getFunction().getName()))));
          _switchResult = Collections.<Code.Stmt>unmodifiableList(CollectionLiterals.<Code.Stmt>newArrayList(_run));
        }
      }
      if (!_matched) {
        String _name = operation.eClass().getName();
        String _plus = (MilvusStatements.NOT_MAPPED + _name);
        throw Unsupported.of(_plus);
      }
      _xblockexpression = _switchResult;
    }
    return _xblockexpression;
  }

  /**
   * The Milvus collection property for a portable one; the values are strings, as the server stores them.
   */
  private Code.Entries propertyEntry(final SetPropertyOp operation) {
    Code.Entries _xblockexpression = null;
    {
      final Code.Expr value = Literals.of(operation.getValue());
      Code.Entries _switchResult = null;
      ECollectionProperty _property = operation.getProperty();
      if (_property != null) {
        switch (_property) {
          case TTL:
            Code.Entries _xblockexpression_1 = null;
            {
              Code.Expr _xifexpression = null;
              if ((value instanceof Code.Num)) {
                _xifexpression = Code.text(Py.num(((Code.Num)value).value()));
              } else {
                _xifexpression = value;
              }
              final Code.Expr seconds = _xifexpression;
              Pair<String, Code.Expr> _mappedTo = Pair.<String, Code.Expr>of("collection.ttl.seconds", seconds);
              _xblockexpression_1 = Code.entries(Collections.<String, Code.Expr>unmodifiableMap(CollectionLiterals.<String, Code.Expr>newHashMap(_mappedTo)));
            }
            _switchResult = _xblockexpression_1;
            break;
          case DESCRIPTION:
            Pair<String, Code.Expr> _mappedTo = Pair.<String, Code.Expr>of("collection.description", value);
            _switchResult = Code.entries(Collections.<String, Code.Expr>unmodifiableMap(CollectionLiterals.<String, Code.Expr>newHashMap(_mappedTo)));
            break;
          case CONSISTENCY:
            Code.Entries _xblockexpression_2 = null;
            {
              if ((!(value instanceof Code.Text))) {
                throw Unsupported.of("a consistency that is not a level name");
              }
              final EConsistencyLevel level = EConsistencyLevel.get(((Code.Text) value).value());
              if ((level == null)) {
                String _value = ((Code.Text) value).value();
                String _plus = ("consistency " + _value);
                throw Unsupported.of(_plus);
              }
              Code.Expr _consistency = this.schema.consistency(level);
              Code.Text _text = Code.text(((Code.Sym) _consistency).name());
              Pair<String, Code.Text> _mappedTo_1 = Pair.<String, Code.Text>of("consistency_level", _text);
              _xblockexpression_2 = Code.entries(Collections.<String, Code.Text>unmodifiableMap(CollectionLiterals.<String, Code.Text>newHashMap(_mappedTo_1)));
            }
            _switchResult = _xblockexpression_2;
            break;
          case DYNAMIC:
            Code.Entries _xblockexpression_3 = null;
            {
              if ((!(value instanceof Code.Flag))) {
                throw Unsupported.of("a dynamic setting that is not true or false");
              }
              Code.Text _text = Code.text(String.valueOf(((Code.Flag) value).value()));
              Pair<String, Code.Text> _mappedTo_1 = Pair.<String, Code.Text>of("dynamicfield.enabled", _text);
              _xblockexpression_3 = Code.entries(Collections.<String, Code.Text>unmodifiableMap(CollectionLiterals.<String, Code.Text>newHashMap(_mappedTo_1)));
            }
            _switchResult = _xblockexpression_3;
            break;
          case DELETION_PROTECTION:
            throw Unsupported.of("deletion-protection; Milvus has no collection property that blocks dropping a collection");
          case TAGS:
            throw Unsupported.of("collection tags; Milvus collections have no tags");
          default:
            break;
        }
      }
      _xblockexpression = _switchResult;
    }
    return _xblockexpression;
  }

  protected List<Code.Stmt> _body(final Drop it) {
    List<Code.Stmt> _xblockexpression = null;
    {
      final Concept concept = it.getTarget();
      List<Code.Stmt> _switchResult = null;
      boolean _matched = false;
      if (concept instanceof VectorCollection) {
        _matched=true;
        List<Code.Stmt> _xblockexpression_1 = null;
        {
          final Code.Text name = Code.text(((VectorCollection)concept).getName());
          final List<Code.Stmt> steps = CollectionLiterals.<Code.Stmt>newArrayList();
          boolean _aliased = this.aliased(((VectorCollection)concept));
          if (_aliased) {
            Code.Stmt _run = MilvusStatements.run(Code.runtime("drop_aliases", MilvusSchema.kw("collection_name", name)));
            steps.add(_run);
          }
          Code.Stmt _run_1 = MilvusStatements.run(Code.client("drop_collection", MilvusSchema.kw("collection_name", name)));
          steps.add(_run_1);
          List<Code.Stmt> _xifexpression = null;
          boolean _isIfExists = it.isIfExists();
          if (_isIfExists) {
            Code.Call _runtime = Code.runtime("has_collection", MilvusSchema.kw("collection_name", name));
            Code.When _when = new Code.When(_runtime, false, steps);
            _xifexpression = Collections.<Code.Stmt>unmodifiableList(CollectionLiterals.<Code.Stmt>newArrayList(((Code.Stmt) _when)));
          } else {
            _xifexpression = steps;
          }
          _xblockexpression_1 = _xifexpression;
        }
        _switchResult = _xblockexpression_1;
      }
      if (!_matched) {
        if (concept instanceof Alias) {
          _matched=true;
          Code.Stmt _run = MilvusStatements.run(Code.client("drop_alias", MilvusSchema.kw("alias", Code.text(((Alias)concept).getName()))));
          _switchResult = Collections.<Code.Stmt>unmodifiableList(CollectionLiterals.<Code.Stmt>newArrayList(_run));
        }
      }
      if (!_matched) {
        if (concept instanceof Partition) {
          _matched=true;
          _switchResult = this.dropPartition(this.member(concept, "a partition"), ((Partition)concept).getName());
        }
      }
      if (!_matched) {
        if (concept instanceof Tenant) {
          _matched=true;
          _switchResult = this.dropSlice(this.member(concept, "a tenant"), ((Tenant)concept).getName());
        }
      }
      if (!_matched) {
        if (concept instanceof Namespace) {
          _matched=true;
          _switchResult = this.dropSlice(this.member(concept, "a namespace"), ((Namespace)concept).getKey());
        }
      }
      if (!_matched) {
        if (concept instanceof VectorIndex) {
          _matched=true;
          _switchResult = this.dropIndex(this.indexCollection(((Index)concept)), ((Index)concept));
        }
      }
      if (!_matched) {
        if (concept instanceof PayloadIndex) {
          _matched=true;
          _switchResult = this.dropIndex(this.indexCollection(((Index)concept)), ((Index)concept));
        }
      }
      if (!_matched) {
        if (concept instanceof Database) {
          _matched=true;
          Code.Stmt _run = MilvusStatements.run(Code.client("drop_database", MilvusSchema.kw("db_name", Code.text(((Database)concept).getName()))));
          _switchResult = Collections.<Code.Stmt>unmodifiableList(CollectionLiterals.<Code.Stmt>newArrayList(_run));
        }
      }
      if (!_matched) {
        if (concept instanceof VectorField) {
          _matched=true;
          Code.Stmt _dropField = this.dropField(((Field)concept));
          _switchResult = Collections.<Code.Stmt>unmodifiableList(CollectionLiterals.<Code.Stmt>newArrayList(_dropField));
        }
      }
      if (!_matched) {
        if (concept instanceof PayloadField) {
          _matched=true;
          Code.Stmt _dropField = this.dropField(((Field)concept));
          _switchResult = Collections.<Code.Stmt>unmodifiableList(CollectionLiterals.<Code.Stmt>newArrayList(_dropField));
        }
      }
      if (!_matched) {
        if (concept instanceof Function) {
          _matched=true;
          List<Code.Stmt> _xblockexpression_1 = null;
          {
            final VectorCollection collection = this.member(concept, "a function");
            Code.Stmt _run = MilvusStatements.run(Code.client("drop_collection_function", MilvusSchema.kw("collection_name", Code.text(collection.getName()), "function_name", Code.text(((Function)concept).getName()))));
            _xblockexpression_1 = Collections.<Code.Stmt>unmodifiableList(CollectionLiterals.<Code.Stmt>newArrayList(_run));
          }
          _switchResult = _xblockexpression_1;
        }
      }
      if (!_matched) {
        if (concept instanceof FileResource) {
          _matched=true;
          Code.Stmt _run = MilvusStatements.run(Code.runtime("remove_file_resource", MilvusSchema.kw("name", Code.text(((FileResource)concept).getName()))));
          _switchResult = Collections.<Code.Stmt>unmodifiableList(CollectionLiterals.<Code.Stmt>newArrayList(_run));
        }
      }
      if (!_matched) {
        if (concept instanceof Connection) {
          _matched=true;
          throw Unsupported.of("dropping a connection; a connection is the program endpoint, not a Milvus object");
        }
      }
      if (!_matched) {
        if (concept instanceof VectorDatabase) {
          _matched=true;
          throw Unsupported.of("dropping a deployment; Milvus drops collections and logical databases, not the server");
        }
      }
      if (!_matched) {
        if (concept instanceof Cluster) {
          _matched=true;
          throw Unsupported.of("dropping a cluster; Milvus drops collections and logical databases, not the cluster");
        }
      }
      if (!_matched) {
        if (concept instanceof Analyzer) {
          _matched=true;
          throw Unsupported.of("dropping an analyzer; Milvus stores analyzers inside field definitions, not as objects");
        }
      }
      if (!_matched) {
        if (concept instanceof AnalyzerFilter) {
          _matched=true;
          throw Unsupported.of("dropping an analyzer filter; Milvus stores analyzers inside field definitions, not as objects");
        }
      }
      if (!_matched) {
        if (concept instanceof FieldLimit) {
          _matched=true;
          throw Unsupported.of("dropping a field limit; Milvus requires max_length and max_capacity on their fields");
        }
      }
      if (!_matched) {
        if (concept instanceof EmbeddingModel) {
          _matched=true;
          throw Unsupported.of(("embedding models" + MilvusStatements.NO_MODEL_OBJECTS));
        }
      }
      if (!_matched) {
        if (concept instanceof GenerativeModel) {
          _matched=true;
          throw Unsupported.of(MilvusStatements.GENERATION);
        }
      }
      if (!_matched) {
        if (concept instanceof Reranker) {
          _matched=true;
          throw Unsupported.of((("rerankers" + MilvusStatements.NO_MODEL_OBJECTS) + " and per-search rankers"));
        }
      }
      if (!_matched) {
        if (concept instanceof Quantization) {
          _matched=true;
          throw Unsupported.of("dropping quantization; Milvus sets quantization through the index type of a vector index");
        }
      }
      if (!_matched) {
        if (concept instanceof ReplicationConfig) {
          _matched=true;
          throw Unsupported.of(MilvusStatements.REPLICATION);
        }
      }
      if (!_matched) {
        if (concept instanceof ShardConfig) {
          _matched=true;
          throw Unsupported.of("dropping sharding; Milvus fixes shards_num when it creates a collection");
        }
      }
      if (!_matched) {
        if (concept instanceof StorageConfig) {
          _matched=true;
          throw Unsupported.of("storage settings as an object; Milvus sets mmap per collection, field or index, and storage for the whole server");
        }
      }
      if (!_matched) {
        if (concept instanceof AuthConfig) {
          _matched=true;
          _switchResult = this.dropAuthentication(((AuthConfig)concept), it.isIfExists());
        }
      }
      if (!_matched) {
        if (concept instanceof RoleBinding) {
          _matched=true;
          Code.Stmt _run = MilvusStatements.run(Code.runtime("drop_role", MilvusSchema.kw("role_name", Code.text(((RoleBinding)concept).getRoleName()), "if_exists", Code.flag(it.isIfExists()))));
          _switchResult = Collections.<Code.Stmt>unmodifiableList(CollectionLiterals.<Code.Stmt>newArrayList(_run));
        }
      }
      if (!_matched) {
        if (concept instanceof MetricsConfig) {
          _matched=true;
          throw Unsupported.of(MilvusStatements.METRICS);
        }
      }
      if (!_matched) {
        if (concept instanceof BackupSchedule) {
          _matched=true;
          throw Unsupported.of("backup schedules; Milvus creates snapshots only on request");
        }
      }
      if (!_matched) {
        if (concept instanceof ClusterLimit) {
          _matched=true;
          throw Unsupported.of(MilvusStatements.CLUSTER_LIMITS);
        }
      }
      if (!_matched) {
        if (concept instanceof CollectionLimit) {
          _matched=true;
          throw Unsupported.of("collection limits; Milvus sets them for the whole server in milvus.yaml (proxy.maxFieldNum, proxy.maxShardNum, proxy.maxDimension, rootCoord.maxPartitionNum)");
        }
      }
      if (!_matched) {
        String _name = concept.eClass().getName();
        String _plus = ((MilvusStatements.NOT_MAPPED + "dropping a ") + _name);
        throw Unsupported.of(_plus);
      }
      _xblockexpression = _switchResult;
    }
    return _xblockexpression;
  }

  /**
   * Whether the script gives the collection an alias (declared, added or swapped to it). Milvus refuses to drop a collection
   * that still has aliases, so such a drop removes them first.
   */
  private boolean aliased(final VectorCollection collection) {
    return (IterableExtensions.<Alias>exists(EcoreUtil2.<Alias>getAllContentsOfType(this.script, Alias.class), ((Function1<Alias, Boolean>) (Alias alias) -> {
      VectorCollection _collection = alias.getCollection();
      return Boolean.valueOf((_collection == collection));
    })) || IterableExtensions.<SwapAlias>exists(EcoreUtil2.<SwapAlias>getAllContentsOfType(this.script, SwapAlias.class), ((Function1<SwapAlias, Boolean>) (SwapAlias swap) -> {
      VectorCollection _newCollection = swap.getNewCollection();
      return Boolean.valueOf((_newCollection == collection));
    })));
  }

  private Code.Stmt dropField(final Field field) {
    return MilvusStatements.run(Code.runtime("drop_field", MilvusSchema.kw("collection_name", Code.text(this.member(field, "a field").getName()), "field_name", Code.text(ModelUtil.fieldName(field)))));
  }

  private List<Code.Stmt> dropPartition(final VectorCollection collection, final String partition) {
    List<Code.Stmt> _xblockexpression = null;
    {
      final Code.Text name = Code.text(collection.getName());
      Code.Stmt _run = MilvusStatements.run(Code.client("release_partitions", MilvusSchema.kw("collection_name", name, "partition_names", Code.texts(Collections.<String>unmodifiableList(CollectionLiterals.<String>newArrayList(partition))))));
      Code.Stmt _run_1 = MilvusStatements.run(Code.client("drop_partition", MilvusSchema.kw("collection_name", name, "partition_name", Code.text(partition))));
      _xblockexpression = Collections.<Code.Stmt>unmodifiableList(CollectionLiterals.<Code.Stmt>newArrayList(_run, _run_1));
    }
    return _xblockexpression;
  }

  /**
   * Dropping a tenant or namespace removes its records: its partition, or its rows when it is a partition key value.
   */
  private List<Code.Stmt> dropSlice(final VectorCollection collection, final String slice) {
    List<Code.Stmt> _xblockexpression = null;
    {
      final Field key = ModelUtil.partitionKey(collection);
      if ((key == null)) {
        return this.dropPartition(collection, slice);
      }
      String _fieldName = ModelUtil.fieldName(key);
      String _plus = (_fieldName + " == ");
      String _str = Py.str(slice);
      String _plus_1 = (_plus + _str);
      Code.Call _runtime = Code.runtime("delete_rows", MilvusSchema.kw("collection_name", Code.text(collection.getName()), 
        "filter", Code.text(_plus_1)));
      Code.Return _return = new Code.Return(_runtime);
      _xblockexpression = Collections.<Code.Stmt>unmodifiableList(CollectionLiterals.<Code.Stmt>newArrayList(((Code.Stmt) _return)));
    }
    return _xblockexpression;
  }

  /**
   * Milvus drops a vector index only while the collection is released.
   */
  private List<Code.Stmt> dropIndex(final VectorCollection collection, final Index index) {
    List<Code.Stmt> _xblockexpression = null;
    {
      final Code.Text name = Code.text(collection.getName());
      final Code.Stmt drop = MilvusStatements.run(Code.client("drop_index", MilvusSchema.kw("collection_name", name, "index_name", Code.text(index.getName()))));
      List<Code.Stmt> _xifexpression = null;
      if ((index instanceof VectorIndex)) {
        Code.Stmt _run = MilvusStatements.run(Code.client("release_collection", MilvusSchema.kw("collection_name", name)));
        _xifexpression = Collections.<Code.Stmt>unmodifiableList(CollectionLiterals.<Code.Stmt>newArrayList(_run, drop));
      } else {
        _xifexpression = Collections.<Code.Stmt>unmodifiableList(CollectionLiterals.<Code.Stmt>newArrayList(drop));
      }
      _xblockexpression = _xifexpression;
    }
    return _xblockexpression;
  }

  protected List<Code.Stmt> _body(final Insert it) {
    List<Code.Stmt> _xblockexpression = null;
    {
      this.readOnly(it.getCollection(), "inserts");
      this.statementTtl(it, it.getCollection());
      this.schema.note(it, "writeConsistency", "recordCountHint");
      final Code.Entries args = MilvusSchema.kw("collection_name", Code.text(it.getCollection().getName()), "rows", this.rows(it.getSource()), "primary_key", Code.text(this.primaryKey(it.getCollection())));
      boolean _written = ModelUtil.written(it, "onConflict");
      if (_written) {
        args.put("on_conflict", Code.text(it.getOnConflict().getLiteral()));
      }
      boolean _isAutoId = it.getCollection().isAutoId();
      if (_isAutoId) {
        args.put("auto_id", Code.flag(true));
      }
      MilvusStatements.lengths(args, it.getCollection());
      this.writeScope(args, it.getCollection(), it.getNamespace(), it.getTenant(), it.getPartition());
      _xblockexpression = this.write("insert_rows", args);
    }
    return _xblockexpression;
  }

  protected List<Code.Stmt> _body(final Upsert it) {
    List<Code.Stmt> _xblockexpression = null;
    {
      this.readOnly(it.getCollection(), "upserts");
      this.statementTtl(it, it.getCollection());
      this.schema.note(it, "writeConsistency", "recordCountHint");
      final Code.Entries args = MilvusSchema.kw("collection_name", Code.text(it.getCollection().getName()), "rows", this.rows(it.getSource()));
      MilvusStatements.lengths(args, it.getCollection());
      this.writeScope(args, it.getCollection(), it.getNamespace(), it.getTenant(), it.getPartition());
      boolean _written = ModelUtil.written(it, "batchSize");
      if (_written) {
        args.put("batch_size", Code.num(it.getBatchSize()));
      }
      _xblockexpression = this.write("upsert_rows", args);
    }
    return _xblockexpression;
  }

  protected List<Code.Stmt> _body(final Update it) {
    List<Code.Stmt> _xblockexpression = null;
    {
      this.readOnly(it.getCollection(), "updates");
      boolean _written = ModelUtil.written(it, "ifVersion");
      if (_written) {
        throw Unsupported.of("if-version; Milvus writes have no version condition");
      }
      this.schema.note(it, "writeConsistency", "recordCountHint");
      final MilvusFilter where = this.scopedFilter(it.getCollection(), it.getFilter(), it.getNamespace(), it.getTenant());
      final Code.Entries args = MilvusSchema.kw("collection_name", Code.text(it.getCollection().getName()), "primary_key", Code.text(this.primaryKey(it.getCollection())));
      boolean _isEmpty = it.getIds().isEmpty();
      boolean _not = (!_isEmpty);
      if (_not) {
        final Function1<Literal, Code.Expr> _function = (Literal it_1) -> {
          return MilvusNumbers.of(it_1);
        };
        args.put("ids", Code.items(ListExtensions.<Literal, Code.Expr>map(it.getIds(), _function)));
      }
      boolean _isEmpty_1 = where.isEmpty();
      boolean _not_1 = (!_isEmpty_1);
      if (_not_1) {
        args.put("filter", where.code());
      }
      RecordLiteral _values = it.getValues();
      boolean _tripleNotEquals = (_values != null);
      if (_tripleNotEquals) {
        args.put("values", this.record(it.getValues()));
      }
      RecordSource _source = it.getSource();
      boolean _tripleNotEquals_1 = (_source != null);
      if (_tripleNotEquals_1) {
        args.put("rows", this.rows(it.getSource()));
      }
      boolean _written_1 = ModelUtil.written(it, "mode");
      if (_written_1) {
        args.put("mode", Code.text(it.getMode().getLiteral()));
      }
      boolean _isEmpty_2 = it.getRemovedFields().isEmpty();
      boolean _not_2 = (!_isEmpty_2);
      if (_not_2) {
        final Function1<Field, String> _function_1 = (Field it_1) -> {
          return ModelUtil.fieldName(it_1);
        };
        args.put("remove", Code.texts(ListExtensions.<Field, String>map(it.getRemovedFields(), _function_1)));
      }
      boolean _isEmpty_3 = it.getAppendFields().isEmpty();
      boolean _not_3 = (!_isEmpty_3);
      if (_not_3) {
        final Function1<Field, String> _function_2 = (Field it_1) -> {
          return ModelUtil.fieldName(it_1);
        };
        args.put("append", Code.texts(ListExtensions.<Field, String>map(it.getAppendFields(), _function_2)));
      }
      boolean _isEmpty_4 = it.getArrayRemoveFields().isEmpty();
      boolean _not_4 = (!_isEmpty_4);
      if (_not_4) {
        final Function1<Field, String> _function_3 = (Field it_1) -> {
          return ModelUtil.fieldName(it_1);
        };
        args.put("pull", Code.texts(ListExtensions.<Field, String>map(it.getArrayRemoveFields(), _function_3)));
      }
      MilvusStatements.lengths(args, it.getCollection());
      this.partitionName(args, it.getCollection(), it.getNamespace(), it.getTenant(), it.getPartition());
      _xblockexpression = this.write("update_rows", args);
    }
    return _xblockexpression;
  }

  protected List<Code.Stmt> _body(final Delete it) {
    List<Code.Stmt> _xblockexpression = null;
    {
      this.readOnly(it.getCollection(), "deletes");
      this.schema.note(it, "writeConsistency");
      final MilvusFilter where = this.scopedFilter(it.getCollection(), it.getFilter(), it.getNamespace(), it.getTenant());
      boolean _written = ModelUtil.written(it, "deleteLimit");
      if (_written) {
        return this.deleteFirst(it, where);
      }
      if (((it.isDeleteAll() && it.getIds().isEmpty()) && where.isEmpty())) {
        if ((((it.getNamespace() == null) && (it.getTenant() == null)) && (it.getPartition() == null))) {
          Code.Call _runtime = Code.runtime("delete_all", MilvusSchema.kw("collection_name", Code.text(it.getCollection().getName())));
          Code.Return _return = new Code.Return(_runtime);
          return Collections.<Code.Stmt>unmodifiableList(CollectionLiterals.<Code.Stmt>newArrayList(((Code.Stmt) _return)));
        }
        return this.deleteFirst(it, where);
      }
      final Code.Entries args = MilvusSchema.kw("collection_name", Code.text(it.getCollection().getName()));
      if (((!it.getIds().isEmpty()) && where.isEmpty())) {
        final Function1<Literal, Code.Expr> _function = (Literal it_1) -> {
          return MilvusNumbers.of(it_1);
        };
        args.put("ids", Code.items(ListExtensions.<Literal, Code.Expr>map(it.getIds(), _function)));
      }
      if (((!it.getIds().isEmpty()) && (!where.isEmpty()))) {
        String _primaryKey = this.primaryKey(it.getCollection());
        String _plus = (_primaryKey + " in [");
        final Function1<Literal, String> _function_1 = (Literal it_1) -> {
          return where.value(it_1);
        };
        String _join = IterableExtensions.join(ListExtensions.<Literal, String>map(it.getIds(), _function_1), ", ");
        String _plus_1 = (_plus + _join);
        String _plus_2 = (_plus_1 + "]");
        where.add(_plus_2);
      }
      boolean _isEmpty = where.isEmpty();
      boolean _not = (!_isEmpty);
      if (_not) {
        args.put("filter", where.code());
      }
      this.partitionName(args, it.getCollection(), it.getNamespace(), it.getTenant(), it.getPartition());
      _xblockexpression = this.write("delete_rows", args);
    }
    return _xblockexpression;
  }

  /**
   * Deletes by keys the runtime selects: the first n matching records in primary key order (Milvus deletes take no
   * limit), or every record of a partition (a Milvus delete needs ids or a filter).
   */
  private List<Code.Stmt> deleteFirst(final Delete delete, final MilvusFilter where) {
    List<Code.Stmt> _xblockexpression = null;
    {
      final VectorCollection collection = delete.getCollection();
      boolean _isEmpty = delete.getIds().isEmpty();
      boolean _not = (!_isEmpty);
      if (_not) {
        String _primaryKey = this.primaryKey(collection);
        String _plus = (_primaryKey + " in [");
        final Function1<Literal, String> _function = (Literal it) -> {
          return where.value(it);
        };
        String _join = IterableExtensions.join(ListExtensions.<Literal, String>map(delete.getIds(), _function), ", ");
        String _plus_1 = (_plus + _join);
        String _plus_2 = (_plus_1 + "]");
        where.add(_plus_2);
      }
      final Code.Entries args = MilvusSchema.kw("collection_name", Code.text(collection.getName()), "primary_key", Code.text(this.primaryKey(collection)));
      boolean _written = ModelUtil.written(delete, "deleteLimit");
      if (_written) {
        args.put("limit", Code.num(delete.getDeleteLimit()));
      }
      boolean _isEmpty_1 = where.isEmpty();
      boolean _not_1 = (!_isEmpty_1);
      if (_not_1) {
        args.put("filter", where.code());
      }
      this.partitionName(args, collection, delete.getNamespace(), delete.getTenant(), delete.getPartition());
      _xblockexpression = this.write("delete_matching", args);
    }
    return _xblockexpression;
  }

  private static void lengths(final Code.Entries args, final VectorCollection collection) {
    final Code.Entries lengths = MilvusSchema.lengths(collection);
    if ((lengths != null)) {
      args.put("lengths", lengths);
    }
  }

  private void statementTtl(final EObject statement, final VectorCollection collection) {
    boolean _written = ModelUtil.written(statement, "ttlSeconds");
    boolean _not = (!_written);
    if (_not) {
      return;
    }
    Field _ttlField = collection.getTtlField();
    boolean _tripleNotEquals = (_ttlField != null);
    if (_tripleNotEquals) {
      throw Unsupported.of(("per-statement ttl on a collection with a ttl-field" + MilvusStatements.PENDING));
    }
    throw Unsupported.of("per-statement ttl; Milvus expires records by the collection ttl or by a timestamptz ttl field");
  }

  protected List<Code.Stmt> _body(final BulkImport it) {
    List<Code.Stmt> _xblockexpression = null;
    {
      this.readOnly(it.getCollection(), "imports");
      boolean _isContinuous = it.isContinuous();
      if (_isContinuous) {
        throw Unsupported.of("continuous import; a Milvus import job reads a fixed set of files");
      }
      String _xifexpression = null;
      boolean _contains = it.getLocation().contains("://");
      if (_contains) {
        _xifexpression = it.getLocation().substring(0, it.getLocation().indexOf("://"));
      } else {
        _xifexpression = "file";
      }
      final String scheme = _xifexpression;
      boolean _notEquals = (!Objects.equals(scheme, "file"));
      if (_notEquals) {
        return this.serverImport(it, scheme);
      }
      boolean _xifexpression_1 = false;
      boolean _written = ModelUtil.written(it, "format");
      if (_written) {
        EImportFormat _format = it.getFormat();
        _xifexpression_1 = Objects.equals(_format, EImportFormat.CSV);
      } else {
        _xifexpression_1 = it.getLocation().toLowerCase().endsWith(".csv");
      }
      if (_xifexpression_1) {
        throw Unsupported.of(
          ("a CSV file of the machine that runs the program; the program would send its cells as text, which Milvus takes for text fields only." + " Convert the file to JSON Lines, or put it into the bucket of the server, which reads CSV itself"));
      }
      this.schema.note(it, "parallelism", "async");
      final Code.Entries read = MilvusSchema.kw("location", Code.text(it.getLocation()));
      boolean _written_1 = ModelUtil.written(it, "format");
      if (_written_1) {
        read.put("format", Code.text(it.getFormat().getLiteral()));
      }
      final Code.Entries args = MilvusSchema.kw("collection_name", Code.text(it.getCollection().getName()), "rows", Code.runtime("read_records", read));
      final boolean upsert = (ModelUtil.written(it, "onConflict") && (Objects.equals(it.getOnConflict(), EConflictPolicy.UPDATE) || Objects.equals(it.getOnConflict(), EConflictPolicy.REPLACE)));
      if ((!upsert)) {
        args.put("primary_key", Code.text(this.primaryKey(it.getCollection())));
      }
      if (((!upsert) && ModelUtil.written(it, "onConflict"))) {
        args.put("on_conflict", Code.text(it.getOnConflict().getLiteral()));
      }
      MilvusStatements.lengths(args, it.getCollection());
      this.writeScope(args, it.getCollection(), it.getNamespace(), it.getTenant(), null);
      boolean _written_2 = ModelUtil.written(it, "batchSize");
      if (_written_2) {
        args.put("batch_size", Code.num(it.getBatchSize()));
      }
      String _xifexpression_2 = null;
      if (upsert) {
        _xifexpression_2 = "upsert_rows";
      } else {
        _xifexpression_2 = "insert_rows";
      }
      Code.Call _runtime = Code.runtime(_xifexpression_2, args);
      Code.Return _return = new Code.Return(_runtime);
      _xblockexpression = Collections.<Code.Stmt>unmodifiableList(CollectionLiterals.<Code.Stmt>newArrayList(_return));
    }
    return _xblockexpression;
  }

  /**
   * A Milvus import job (REST /v2/vectordb/jobs/import): the server reads the file from its own bucket, so the path is
   * the location without scheme and bucket.
   */
  private List<Code.Stmt> serverImport(final BulkImport job, final String scheme) {
    List<Code.Stmt> _xblockexpression = null;
    {
      boolean _contains = MilvusStatements.IMPORT_SCHEMES.contains(scheme);
      boolean _not = (!_contains);
      if (_not) {
        throw Unsupported.of((("import from " + scheme) + "; Milvus imports files from its object storage bucket"));
      }
      boolean _written = ModelUtil.written(job, "onConflict");
      if (_written) {
        throw Unsupported.of("the \'on-conflict\' clause with a server-side import; Milvus import jobs take no conflict policy");
      }
      if ((ModelUtil.written(job, "format") && (!MilvusStatements.IMPORT_FORMATS.contains(job.getFormat())))) {
        String _literal = job.getFormat().getLiteral();
        String _plus = ("import format " + _literal);
        String _plus_1 = (_plus + "; Milvus imports JSON, JSON Lines, Parquet, NumPy and CSV files");
        throw Unsupported.of(_plus_1);
      }
      this.schema.note(job, "batchSize", "parallelism");
      String _location = job.getLocation();
      int _length = scheme.length();
      int _plus_2 = (_length + 3);
      final String path = _location.substring(_plus_2);
      boolean _contains_1 = path.contains("/");
      boolean _not_1 = (!_contains_1);
      if (_not_1) {
        throw Unsupported.of("an import location without an object path");
      }
      int _indexOf = path.indexOf("/");
      int _plus_3 = (_indexOf + 1);
      String _substring = path.substring(_plus_3);
      Code.Items _texts = Code.texts(Collections.<String>unmodifiableList(CollectionLiterals.<String>newArrayList(_substring)));
      final Code.Entries args = MilvusSchema.kw("collection_name", Code.text(job.getCollection().getName()), "files", Code.items(Collections.<Code.Expr>unmodifiableList(CollectionLiterals.<Code.Expr>newArrayList(_texts))));
      final VectorCollection collection = job.getCollection();
      String _elvis = null;
      Tenant _tenant = job.getTenant();
      String _name = null;
      if (_tenant!=null) {
        _name=_tenant.getName();
      }
      if (_name != null) {
        _elvis = _name;
      } else {
        String _namespace = job.getNamespace();
        _elvis = _namespace;
      }
      final String slice = _elvis;
      if (((job.getPartition() != null) || ((slice != null) && (ModelUtil.partitionKey(collection) == null)))) {
        String _elvis_1 = null;
        Partition _partition = job.getPartition();
        String _name_1 = null;
        if (_partition!=null) {
          _name_1=_partition.getName();
        }
        if (_name_1 != null) {
          _elvis_1 = _name_1;
        } else {
          _elvis_1 = slice;
        }
        args.put("partition_name", Code.text(_elvis_1));
      } else {
        if ((slice != null)) {
          throw Unsupported.of("a tenant or namespace with a server-side import into a partition-key collection; the import file must carry the key");
        }
      }
      boolean _isAsync = job.isAsync();
      boolean _not_2 = (!_isAsync);
      args.put("wait", Code.flag(_not_2));
      Code.Call _runtime = Code.runtime("bulk_import", args);
      Code.Return _return = new Code.Return(_runtime);
      _xblockexpression = Collections.<Code.Stmt>unmodifiableList(CollectionLiterals.<Code.Stmt>newArrayList(_return));
    }
    return _xblockexpression;
  }

  protected List<Code.Stmt> _body(final Transaction it) {
    throw Unsupported.of("multi-statement transactions; Milvus has no transaction API (every write commits on its own)");
  }

  /**
   * Milvus 3 acknowledges a write only after logging it, and strong reads see it at once, so 'wait' needs no
   * flush; flushing per write would also hit the server's flush rate limit (one per collection every 10 s).
   */
  private List<Code.Stmt> write(final String op, final Code.Entries args) {
    Code.Call _runtime = Code.runtime(op, args);
    Code.Return _return = new Code.Return(_runtime);
    return Collections.<Code.Stmt>unmodifiableList(CollectionLiterals.<Code.Stmt>newArrayList(_return));
  }

  protected List<Code.Stmt> _body(final Load it) {
    List<Code.Stmt> _xblockexpression = null;
    {
      final Code.Entries args = MilvusSchema.kw("collection_name", Code.text(it.getCollection().getName()));
      boolean _isEmpty = it.getPartitions().isEmpty();
      boolean _not = (!_isEmpty);
      if (_not) {
        final Function1<Partition, String> _function = (Partition it_1) -> {
          return it_1.getName();
        };
        args.put("partition_names", Code.texts(ListExtensions.<Partition, String>map(it.getPartitions(), _function)));
      }
      this.extensions(args, it);
      String _xifexpression = null;
      boolean _isEmpty_1 = it.getPartitions().isEmpty();
      if (_isEmpty_1) {
        _xifexpression = "load_collection";
      } else {
        _xifexpression = "load_partitions";
      }
      Code.Stmt _run = MilvusStatements.run(Code.client(_xifexpression, args));
      _xblockexpression = Collections.<Code.Stmt>unmodifiableList(CollectionLiterals.<Code.Stmt>newArrayList(_run));
    }
    return _xblockexpression;
  }

  protected List<Code.Stmt> _body(final Release it) {
    List<Code.Stmt> _xblockexpression = null;
    {
      final Code.Entries args = MilvusSchema.kw("collection_name", Code.text(it.getCollection().getName()));
      boolean _isEmpty = it.getPartitions().isEmpty();
      boolean _not = (!_isEmpty);
      if (_not) {
        final Function1<Partition, String> _function = (Partition it_1) -> {
          return it_1.getName();
        };
        args.put("partition_names", Code.texts(ListExtensions.<Partition, String>map(it.getPartitions(), _function)));
      }
      String _xifexpression = null;
      boolean _isEmpty_1 = it.getPartitions().isEmpty();
      if (_isEmpty_1) {
        _xifexpression = "release_collection";
      } else {
        _xifexpression = "release_partitions";
      }
      Code.Stmt _run = MilvusStatements.run(Code.client(_xifexpression, args));
      _xblockexpression = Collections.<Code.Stmt>unmodifiableList(CollectionLiterals.<Code.Stmt>newArrayList(_run));
    }
    return _xblockexpression;
  }

  protected List<Code.Stmt> _body(final Flush it) {
    Code.Stmt _run = MilvusStatements.run(Code.client("flush", MilvusSchema.kw("collection_name", Code.text(it.getCollection().getName()))));
    return Collections.<Code.Stmt>unmodifiableList(CollectionLiterals.<Code.Stmt>newArrayList(_run));
  }

  protected List<Code.Stmt> _body(final Compact it) {
    List<Code.Stmt> _xblockexpression = null;
    {
      this.readOnly(it.getCollection(), "compaction");
      this.schema.note(it, "targetSegments");
      boolean _isEmpty = this.schema.extValues(it).isEmpty();
      boolean _not = (!_isEmpty);
      if (_not) {
        throw Unsupported.of(("compaction options (clustering, L0, target size)" + MilvusStatements.PENDING));
      }
      boolean _isAsync = it.isAsync();
      boolean _not_1 = (!_isAsync);
      Code.Call _runtime = Code.runtime("compact", MilvusSchema.kw("collection_name", Code.text(it.getCollection().getName()), "wait", Code.flag(_not_1)));
      Code.Return _return = new Code.Return(_runtime);
      _xblockexpression = Collections.<Code.Stmt>unmodifiableList(CollectionLiterals.<Code.Stmt>newArrayList(_return));
    }
    return _xblockexpression;
  }

  protected List<Code.Stmt> _body(final Describe it) {
    List<Code.Stmt> _xblockexpression = null;
    {
      final Code.Entries args = MilvusSchema.kw("collection_name", Code.text(it.getCollection().getName()));
      boolean _isIncludeStats = it.isIncludeStats();
      if (_isIncludeStats) {
        args.put("stats", Code.flag(true));
      }
      boolean _isIncludeIndexProgress = it.isIncludeIndexProgress();
      if (_isIncludeIndexProgress) {
        args.put("index_progress", Code.flag(true));
      }
      Code.Call _runtime = Code.runtime("describe", args);
      Code.Return _return = new Code.Return(_runtime);
      _xblockexpression = Collections.<Code.Stmt>unmodifiableList(CollectionLiterals.<Code.Stmt>newArrayList(_return));
    }
    return _xblockexpression;
  }

  /**
   * A text_embedding function field that the server backfills needs a model provider on the server (bucket E, MAPPING.md note 7).
   */
  protected List<Code.Stmt> _body(final EmbeddingMigration it) {
    throw Unsupported.of(("embedding migration; " + MilvusStatements.NO_MODELS));
  }

  protected List<Code.Stmt> _body(final Snapshot it) {
    List<Code.Stmt> _xblockexpression = null;
    {
      this.snapshotScope(it, it.getScope());
      boolean _isIncremental = it.isIncremental();
      if (_isIncremental) {
        throw Unsupported.of("incremental snapshots; a Milvus snapshot always records the whole collection");
      }
      Tenant _tenant = it.getTenant();
      boolean _tripleNotEquals = (_tenant != null);
      if (_tripleNotEquals) {
        throw Unsupported.of("tenant snapshots; Milvus snapshots whole collections");
      }
      String _elvis = null;
      String _snapshotName = it.getSnapshotName();
      if (_snapshotName != null) {
        _elvis = _snapshotName;
      } else {
        String _name = it.getName();
        _elvis = _name;
      }
      final Code.Entries args = MilvusSchema.kw("collection_name", Code.text(it.getCollection().getName()), "snapshot_name", Code.text(_elvis));
      String _description = it.getDescription();
      boolean _tripleNotEquals_1 = (_description != null);
      if (_tripleNotEquals_1) {
        args.put("description", Code.text(it.getDescription()));
      }
      String _location = it.getLocation();
      boolean _tripleEquals = (_location == null);
      if (_tripleEquals) {
        Code.Stmt _run = MilvusStatements.run(Code.runtime("create_snapshot", args));
        return Collections.<Code.Stmt>unmodifiableList(CollectionLiterals.<Code.Stmt>newArrayList(_run));
      }
      Code.Stmt _run_1 = MilvusStatements.run(Code.runtime("create_snapshot", args));
      String _elvis_1 = null;
      String _snapshotName_1 = it.getSnapshotName();
      if (_snapshotName_1 != null) {
        _elvis_1 = _snapshotName_1;
      } else {
        String _name_1 = it.getName();
        _elvis_1 = _name_1;
      }
      Code.Stmt _run_2 = MilvusStatements.run(Code.runtime("export_snapshot", MilvusSchema.kw("collection_name", Code.text(it.getCollection().getName()), 
        "snapshot_name", Code.text(_elvis_1), "location", Code.text(it.getLocation()))));
      _xblockexpression = Collections.<Code.Stmt>unmodifiableList(CollectionLiterals.<Code.Stmt>newArrayList(_run_1, _run_2));
    }
    return _xblockexpression;
  }

  /**
   * Restores into a new collection: Milvus requires an absent target and keeps a snapshot with its source collection.
   */
  protected List<Code.Stmt> _body(final Restore it) {
    List<Code.Stmt> _xblockexpression = null;
    {
      this.snapshotScope(it, it.getScope());
      String _location = it.getLocation();
      boolean _tripleNotEquals = (_location != null);
      if (_tripleNotEquals) {
        throw Unsupported.of(MilvusStatements.RESTORE_LOCATION);
      }
      final VectorCollection source = this.snapshotSource(it.getSnapshotName());
      VectorCollection _collection = it.getCollection();
      boolean _tripleEquals = (source == _collection);
      if (_tripleEquals) {
        throw Unsupported.of("restoring a snapshot into the collection it was taken from; Milvus restores only into a collection that does not exist");
      }
      final Code.Entries args = MilvusSchema.kw("snapshot_name", Code.text(it.getSnapshotName()), "collection_name", Code.text(it.getCollection().getName()));
      if ((source != null)) {
        args.put("source_collection_name", Code.text(source.getName()));
      }
      boolean _isAsync = it.isAsync();
      boolean _not = (!_isAsync);
      args.put("wait", Code.flag(_not));
      Code.Call _runtime = Code.runtime("restore_snapshot", args);
      Code.Return _return = new Code.Return(_runtime);
      _xblockexpression = Collections.<Code.Stmt>unmodifiableList(CollectionLiterals.<Code.Stmt>newArrayList(_return));
    }
    return _xblockexpression;
  }

  protected List<Code.Stmt> _body(final DropSnapshot it) {
    List<Code.Stmt> _xblockexpression = null;
    {
      String _location = it.getLocation();
      boolean _tripleNotEquals = (_location != null);
      if (_tripleNotEquals) {
        throw Unsupported.of(MilvusStatements.DROP_LOCATION);
      }
      final Code.Entries args = MilvusSchema.kw("snapshot_name", Code.text(it.getSnapshotName()));
      final VectorCollection source = this.snapshotSource(it.getSnapshotName());
      if ((source != null)) {
        args.put("collection_name", Code.text(source.getName()));
      }
      Code.Stmt _run = MilvusStatements.run(Code.runtime("drop_snapshot", args));
      _xblockexpression = Collections.<Code.Stmt>unmodifiableList(CollectionLiterals.<Code.Stmt>newArrayList(_run));
    }
    return _xblockexpression;
  }

  private void snapshotScope(final EObject statement, final ESnapshotScope requested) {
    if ((ModelUtil.written(statement, "scope") && (!Objects.equals(requested, ESnapshotScope.COLLECTION)))) {
      String _literal = requested.getLiteral();
      String _plus = (_literal + " snapshots; Milvus snapshots one collection at a time");
      throw Unsupported.of(_plus);
    }
  }

  /**
   * The collection a snapshot of this script was taken from; the runtime searches every collection otherwise.
   */
  private VectorCollection snapshotSource(final String snapshot) {
    Object _xblockexpression = null;
    {
      List<Snapshot> _allContentsOfType = EcoreUtil2.<Snapshot>getAllContentsOfType(this.script, Snapshot.class);
      for (final Snapshot taken : _allContentsOfType) {
        String _elvis = null;
        String _snapshotName = taken.getSnapshotName();
        if (_snapshotName != null) {
          _elvis = _snapshotName;
        } else {
          String _name = taken.getName();
          _elvis = _name;
        }
        boolean _equals = Objects.equals(_elvis, snapshot);
        if (_equals) {
          return taken.getCollection();
        }
      }
      _xblockexpression = null;
    }
    return ((VectorCollection)_xblockexpression);
  }

  /**
   * A materialized point-in-time copy: snapshot, restore under the new name, drop the snapshot.
   */
  protected List<Code.Stmt> _body(final Clone it) {
    List<Code.Stmt> _xblockexpression = null;
    {
      VectorDatabase _sourceDatabase = it.getSourceDatabase();
      boolean _tripleNotEquals = (_sourceDatabase != null);
      if (_tripleNotEquals) {
        throw Unsupported.of(("cloning a logical database" + MilvusStatements.PENDING));
      }
      if ((ModelUtil.written(it, "mode") && Objects.equals(it.getMode(), ECloneMode.SHALLOW))) {
        throw Unsupported.of("shallow clones; a Milvus restore copies the segment files");
      }
      Literal _asOf = it.getAsOf();
      boolean _tripleNotEquals_1 = (_asOf != null);
      if (_tripleNotEquals_1) {
        throw Unsupported.of("the \'as-of\' clause; Milvus snapshots record the current state only");
      }
      Code.Call _runtime = Code.runtime("clone_collection", MilvusSchema.kw("collection_name", Code.text(it.getSourceCollection().getName()), "target_name", Code.text(it.getTargetName())));
      Code.Return _return = new Code.Return(_runtime);
      _xblockexpression = Collections.<Code.Stmt>unmodifiableList(CollectionLiterals.<Code.Stmt>newArrayList(_return));
    }
    return _xblockexpression;
  }

  /**
   * Reads the source files again (MAPPING.md note 15): refresh_external_collection, then, unless async, its progress until
   * the job completes and a reload, so that the next statement reads the refreshed records; a job of the collection that is
   * still running is waited for first (Milvus runs one refresh job per collection at a time).
   */
  protected List<Code.Stmt> _body(final RefreshExternal it) {
    List<Code.Stmt> _xblockexpression = null;
    {
      ExternalSource _external = it.getCollection().getExternal();
      boolean _tripleEquals = (_external == null);
      if (_tripleEquals) {
        String _name = it.getCollection().getName();
        String _plus = ("refreshing " + _name);
        String _plus_1 = (_plus + ", which is not derived from an external source");
        throw Unsupported.of(_plus_1);
      }
      boolean _isAsync = it.isAsync();
      boolean _not = (!_isAsync);
      Code.Stmt _run = MilvusStatements.run(Code.runtime("refresh_external", MilvusSchema.kw("collection_name", Code.text(it.getCollection().getName()), "wait", Code.flag(_not))));
      _xblockexpression = Collections.<Code.Stmt>unmodifiableList(CollectionLiterals.<Code.Stmt>newArrayList(_run));
    }
    return _xblockexpression;
  }

  protected List<Code.Stmt> _body(final RebuildIndex it) {
    List<Code.Stmt> _xblockexpression = null;
    {
      final VectorCollection collection = this.indexCollection(it.getIndex());
      final Index definition = it.getIndex();
      final Code.Text name = Code.text(collection.getName());
      List<Code.Stmt> _switchResult = null;
      boolean _matched = false;
      if (definition instanceof VectorIndex) {
        _matched=true;
        _switchResult = this.replaceIndex(collection, ((VectorIndex)definition).getName(), this.schema.vectorIndex(collection, this.vectorFieldOf(((VectorIndex)definition)), ((VectorIndex)definition)));
      }
      if (!_matched) {
        if (definition instanceof PayloadIndex) {
          _matched=true;
          List<Code.Stmt> _xblockexpression_1 = null;
          {
            EPayloadIndexKind _kind = ((PayloadIndex)definition).getKind();
            boolean _equals = Objects.equals(_kind, EPayloadIndexKind.FULL_TEXT);
            if (_equals) {
              throw Unsupported.of("rebuilding a full_text payload index; Milvus builds text match with the field");
            }
            Code.Stmt _run = MilvusStatements.run(Code.client("drop_index", MilvusSchema.kw("collection_name", name, "index_name", Code.text(((PayloadIndex)definition).getName()))));
            Code.Stmt _createIndex = this.createIndex(collection, this.schema.payloadIndex(((PayloadIndex)definition)));
            _xblockexpression_1 = Collections.<Code.Stmt>unmodifiableList(CollectionLiterals.<Code.Stmt>newArrayList(_run, _createIndex));
          }
          _switchResult = _xblockexpression_1;
        }
      }
      if (!_matched) {
        String _name = definition.eClass().getName();
        String _plus = (MilvusStatements.NOT_MAPPED + _name);
        throw Unsupported.of(_plus);
      }
      _xblockexpression = _switchResult;
    }
    return _xblockexpression;
  }

  protected List<Code.Stmt> _body(final SwapAlias it) {
    Code.Stmt _run = MilvusStatements.run(Code.client("alter_alias", MilvusSchema.kw("collection_name", Code.text(it.getNewCollection().getName()), "alias", Code.text(it.getAlias().getName()))));
    return Collections.<Code.Stmt>unmodifiableList(CollectionLiterals.<Code.Stmt>newArrayList(_run));
  }

  protected List<Code.Stmt> _body(final Truncate it) {
    List<Code.Stmt> _xblockexpression = null;
    {
      this.readOnly(it.getCollection(), "truncation");
      String _namespace = it.getNamespace();
      boolean _tripleEquals = (_namespace == null);
      if (_tripleEquals) {
        Code.Stmt _run = MilvusStatements.run(Code.client("truncate_collection", MilvusSchema.kw("collection_name", Code.text(it.getCollection().getName()))));
        return Collections.<Code.Stmt>unmodifiableList(CollectionLiterals.<Code.Stmt>newArrayList(_run));
      }
      final MilvusFilter where = this.scopedFilter(it.getCollection(), null, it.getNamespace(), null);
      final Code.Entries args = MilvusSchema.kw("collection_name", Code.text(it.getCollection().getName()));
      boolean _isEmpty = where.isEmpty();
      boolean _not = (!_isEmpty);
      if (_not) {
        args.put("filter", where.code());
        Code.Call _runtime = Code.runtime("delete_rows", args);
        Code.Return _return = new Code.Return(_runtime);
        return Collections.<Code.Stmt>unmodifiableList(CollectionLiterals.<Code.Stmt>newArrayList(((Code.Stmt) _return)));
      }
      args.put("primary_key", Code.text(this.primaryKey(it.getCollection())));
      this.partitionName(args, it.getCollection(), it.getNamespace(), null, null);
      Code.Call _runtime_1 = Code.runtime("delete_matching", args);
      Code.Return _return_1 = new Code.Return(_runtime_1);
      _xblockexpression = Collections.<Code.Stmt>unmodifiableList(CollectionLiterals.<Code.Stmt>newArrayList(_return_1));
    }
    return _xblockexpression;
  }

  protected List<Code.Stmt> _body(final ListObjects it) {
    List<Code.Stmt> _xblockexpression = null;
    {
      final boolean slices = (Objects.equals(it.getKind(), EListKind.TENANTS) || Objects.equals(it.getKind(), EListKind.NAMESPACES));
      if (((slices && (it.getScope() instanceof VectorCollection)) && (ModelUtil.partitionKey(((VectorCollection) it.getScope())) != null))) {
        throw Unsupported.of("listing the tenants or namespaces of a partition-key collection; Milvus does not enumerate partition key values");
      }
      if ((slices && (!(it.getScope() instanceof VectorCollection)))) {
        throw Unsupported.of("listing tenants or namespaces without a collection; Milvus partitions belong to a collection");
      }
      final Code.Entries args = MilvusSchema.kw("kind", Code.text(it.getKind().getLiteral()));
      if (slices) {
        Concept _scope = it.getScope();
        EListKind _kind = it.getKind();
        boolean _equals = Objects.equals(_kind, EListKind.TENANTS);
        args.put("only", Code.texts(this.sliceNames(((VectorCollection) _scope), _equals)));
      }
      Concept _scope_1 = it.getScope();
      boolean _tripleNotEquals = (_scope_1 != null);
      if (_tripleNotEquals) {
        Object _eGet = it.getScope().eGet(it.getScope().eClass().getEStructuralFeature("name"));
        args.put("scope", Code.text(((String) _eGet)));
      }
      String _prefix = it.getPrefix();
      boolean _tripleNotEquals_1 = (_prefix != null);
      if (_tripleNotEquals_1) {
        args.put("prefix", Code.text(it.getPrefix()));
      }
      boolean _written = ModelUtil.written(it, "listLimit");
      if (_written) {
        args.put("limit", Code.num(it.getListLimit()));
      }
      Code.Call _runtime = Code.runtime("list_objects", args);
      Code.Return _return = new Code.Return(_runtime);
      _xblockexpression = Collections.<Code.Stmt>unmodifiableList(CollectionLiterals.<Code.Stmt>newArrayList(_return));
    }
    return _xblockexpression;
  }

  /**
   * The tenants (or namespace keys) this script declares for a collection, inside it or in nested creates.
   */
  private List<String> sliceNames(final VectorCollection collection, final boolean tenants) {
    List<String> _xblockexpression = null;
    {
      final List<String> names = CollectionLiterals.<String>newArrayList();
      List<Concept> _allContentsOfType = EcoreUtil2.<Concept>getAllContentsOfType(this.script, Concept.class);
      for (final Concept concept : _allContentsOfType) {
        if ((((concept instanceof Tenant) && tenants) || ((concept instanceof Namespace) && (!tenants)))) {
          VectorCollection _xtrycatchfinallyexpression = null;
          try {
            VectorCollection _member = this.member(concept, "a slice");
            _xtrycatchfinallyexpression = _member;
          } catch (final Throwable _t) {
            if (_t instanceof Unsupported) {
              _xtrycatchfinallyexpression = null;
            } else {
              throw Exceptions.sneakyThrow(_t);
            }
          }
          final VectorCollection owner = _xtrycatchfinallyexpression;
          if ((owner == collection)) {
            String _xifexpression = null;
            if ((concept instanceof Tenant)) {
              _xifexpression = ((Tenant) concept).getName();
            } else {
              _xifexpression = ((Namespace) concept).getKey();
            }
            names.add(_xifexpression);
          }
        }
      }
      _xblockexpression = names;
    }
    return _xblockexpression;
  }

  protected List<Code.Stmt> _body(final AwaitIndex it) {
    List<Code.Stmt> _xblockexpression = null;
    {
      final VectorCollection collection = this.indexCollection(it.getIndex());
      String _switchResult = null;
      Index _index = it.getIndex();
      final Index definition = _index;
      boolean _matched = false;
      if (definition instanceof VectorIndex) {
        _matched=true;
        _switchResult = ModelUtil.fieldName(this.vectorFieldOf(((VectorIndex)definition)));
      }
      if (!_matched) {
        if (definition instanceof PayloadIndex) {
          _matched=true;
          _switchResult = MilvusFilter.path(((PayloadIndex)definition).getTarget());
        }
      }
      final String field = _switchResult;
      final Code.Entries args = MilvusSchema.kw("collection_name", Code.text(collection.getName()), "index_name", Code.text(it.getIndex().getName()), "field_name", Code.text(field));
      boolean _written = ModelUtil.written(it, "state");
      if (_written) {
        args.put("until", Code.text(it.getState().getLiteral()));
      }
      boolean _written_1 = ModelUtil.written(it, "timeoutSeconds");
      if (_written_1) {
        args.put("timeout", Code.num(it.getTimeoutSeconds()));
      }
      Code.Call _runtime = Code.runtime("await_index", args);
      Code.Return _return = new Code.Return(_runtime);
      _xblockexpression = Collections.<Code.Stmt>unmodifiableList(CollectionLiterals.<Code.Stmt>newArrayList(_return));
    }
    return _xblockexpression;
  }

  protected List<Code.Stmt> _body(final VectorSearch it) {
    List<Code.Stmt> _xblockexpression = null;
    {
      this.reject(it, "asOf", "cursor", "withTotal", "explain", "prefetches", "exact");
      boolean _isEmpty = it.getHighlighted().isEmpty();
      boolean _not = (!_isEmpty);
      if (_not) {
        throw Unsupported.of(MilvusStatements.HIGHLIGHT_WITHOUT_TEXT);
      }
      Reranker _reranker = it.getReranker();
      boolean _tripleNotEquals = (_reranker != null);
      if (_tripleNotEquals) {
        throw Unsupported.of(MilvusStatements.RERANK_WITHOUT_TEXT);
      }
      this.reject(it, "queryModel");
      final VectorField field = this.searchField(it.getCollection(), it.getVectorField());
      final List<Code.Stmt> prelude = CollectionLiterals.<Code.Stmt>newArrayList();
      final Code.Expr data = this.queryData(it.getInput(), it.getCollection(), field, "query_vector", prelude);
      String _xifexpression = null;
      boolean _written = ModelUtil.written(it, "metric");
      if (_written) {
        _xifexpression = this.schema.metricName(it.getMetric());
      } else {
        _xifexpression = this.schema.metric(it.getCollection(), field, ModelUtil.vectorIndex(it.getCollection(), field));
      }
      final String metric = _xifexpression;
      final MilvusFilter where = this.scopedFilter(it.getCollection(), it.getFilter(), it.getNamespace(), it.getTenant());
      ElementScope _elementScope = it.getElementScope();
      boolean _tripleNotEquals_1 = (_elementScope != null);
      if (_tripleNotEquals_1) {
        if ((ModelUtil.written(it.getElementScope(), "collapse") || ModelUtil.written(it.getElementScope(), "collapseK"))) {
          throw Unsupported.of(MilvusStatements.NO_ELEMENT_SCORES);
        }
        where.add(where.element(it.getElementScope().getField(), it.getElementScope().getCondition()));
      }
      _xblockexpression = this.search(it, it.getCollection(), field, prelude, data, metric, where, it.getBoost(), null);
    }
    return _xblockexpression;
  }

  protected List<Code.Stmt> _body(final KeywordSearch it) {
    List<Code.Stmt> _xblockexpression = null;
    {
      this.reject(it, "asOf", "cursor", "withTotal", "explain", "fuzziness", "minShouldMatch");
      Reranker _reranker = it.getReranker();
      boolean _tripleNotEquals = (_reranker != null);
      if (_tripleNotEquals) {
        throw Unsupported.of(("the \'rerank\' clause; " + MilvusStatements.NO_MODELS));
      }
      final Function1<SearchFieldRef, Boolean> _function = (SearchFieldRef it_1) -> {
        return Boolean.valueOf(ModelUtil.written(it_1, "boost"));
      };
      boolean _exists = IterableExtensions.<SearchFieldRef>exists(it.getSearchFields(), _function);
      if (_exists) {
        throw Unsupported.of("per-field boosts in keyword search; Milvus BM25 scores one sparse field per search, without field weights");
      }
      EQueryInputMode _kind = it.getInput().getKind();
      boolean _notEquals = (!Objects.equals(_kind, EQueryInputMode.TEXT));
      if (_notEquals) {
        String _literal = it.getInput().getKind().getLiteral();
        String _plus = ("keyword search with " + _literal);
        String _plus_1 = (_plus + " input; Milvus BM25 takes query text");
        throw Unsupported.of(_plus_1);
      }
      final Function1<SearchFieldRef, Field> _function_1 = (SearchFieldRef it_1) -> {
        return it_1.getField();
      };
      final Function function = this.bm25Function(it.getCollection(), ListExtensions.<SearchFieldRef, Field>map(it.getSearchFields(), _function_1));
      Field _head = IterableExtensions.<Field>head(function.getOutputs());
      final VectorField sparse = ((VectorField) _head);
      Field _xifexpression = null;
      boolean _isEmpty = it.getSearchFields().isEmpty();
      if (_isEmpty) {
        _xifexpression = IterableExtensions.<Field>head(function.getInputs());
      } else {
        _xifexpression = IterableExtensions.<SearchFieldRef>head(it.getSearchFields()).getField();
      }
      final String textField = ModelUtil.fieldName(_xifexpression);
      final MilvusFilter where = this.scopedFilter(it.getCollection(), it.getFilter(), it.getNamespace(), it.getTenant());
      Literal _value = it.getInput().getValue();
      ETextQueryType _xifexpression_1 = null;
      boolean _written = ModelUtil.written(it, "textQueryType");
      if (_written) {
        _xifexpression_1 = it.getTextQueryType();
      } else {
        _xifexpression_1 = ETextQueryType.MATCH;
      }
      Integer _xifexpression_2 = null;
      boolean _written_1 = ModelUtil.written(it, "slop");
      if (_written_1) {
        _xifexpression_2 = Integer.valueOf(it.getSlop());
      } else {
        _xifexpression_2 = null;
      }
      this.textMatch(where, textField, _value, _xifexpression_1, 
        (ModelUtil.written(it, "matchOperator") && Objects.equals(it.getMatchOperator(), EMatchOperator.AND)), _xifexpression_2);
      Code.Expr _of = Literals.of(it.getInput().getValue());
      _xblockexpression = this.search(it, it.getCollection(), sparse, CollectionLiterals.<Code.Stmt>newArrayList(), MilvusStatements.vector("text", Literals.of(it.getInput().getValue())), "BM25", where, it.getBoost(), 
        this.highlighter(it.getCollection(), it.getHighlighted(), Collections.<Code.Expr>unmodifiableList(CollectionLiterals.<Code.Expr>newArrayList(_of))));
    }
    return _xblockexpression;
  }

  /**
   * The filter that narrows a BM25 search to a phrase, a phrase prefix or the texts with every term: BM25 itself matches any
   * term. A null slop leaves Milvus's default of 0.
   */
  private void textMatch(final MilvusFilter where, final String field, final Literal text, final ETextQueryType type, final boolean everyTerm, final Integer slop) {
    if (type != null) {
      switch (type) {
        case MATCH:
          break;
        case PHRASE:
        case PHRASE_PREFIX:
          String _value = where.value(text);
          String _plus = ((("PHRASE_MATCH(" + field) + ", ") + _value);
          String _xifexpression = null;
          if ((slop == null)) {
            _xifexpression = "";
          } else {
            _xifexpression = (", " + slop);
          }
          String _plus_1 = (_plus + _xifexpression);
          String _plus_2 = (_plus_1 + ")");
          where.add(_plus_2);
          break;
        default:
          String _literal = type.getLiteral();
          String _plus_3 = ("text-query " + _literal);
          String _plus_4 = (_plus_3 + "; Milvus keyword search matches terms, phrases and phrase prefixes");
          throw Unsupported.of(_plus_4);
      }
    } else {
      String _literal = type.getLiteral();
      String _plus_3 = ("text-query " + _literal);
      String _plus_4 = (_plus_3 + "; Milvus keyword search matches terms, phrases and phrase prefixes");
      throw Unsupported.of(_plus_4);
    }
    if (everyTerm) {
      if ((!(text instanceof StringLit))) {
        throw Unsupported.of("operator \'and\' with a non-constant query");
      }
      final Function1<String, String> _function = (String it) -> {
        String _str = Py.str(it);
        String _plus_5 = ((("TEXT_MATCH(" + field) + ", ") + _str);
        return (_plus_5 + ")");
      };
      where.add(IterableExtensions.join(ListExtensions.<String, String>map(((List<String>)Conversions.doWrapArray(((StringLit) text).getValue().trim().split("\\s+"))), _function), " and "));
    }
  }

  /**
   * The lexical highlighter of a keyword search, or null without a 'highlight' clause (MAPPING.md note 12): every named field
   * marks the terms of every query text. The fields are analyzed VARCHAR fields (MilvusSchema.textMatched gives them
   * enable_analyzer and enable_match).
   */
  private Code.Make highlighter(final VectorCollection collection, final List<Field> fields, final List<Code.Expr> texts) {
    Code.Make _xblockexpression = null;
    {
      boolean _isEmpty = fields.isEmpty();
      if (_isEmpty) {
        return null;
      }
      for (final Field field : fields) {
        if (((!(field instanceof PayloadField)) || (!Collections.<String>unmodifiableList(CollectionLiterals.<String>newArrayList("VARCHAR")).contains(this.schema.scalarType(((PayloadField) field).getType()))))) {
          throw Unsupported.of(MilvusStatements.HIGHLIGHT_NOT_TEXT);
        }
      }
      final Function1<Field, String> _function = (Field it) -> {
        return ModelUtil.fieldName(it);
      };
      _xblockexpression = Code.make("Highlight", MilvusSchema.kw("fields", Code.texts(ListExtensions.<Field, String>map(fields, _function)), "texts", Code.items(texts)));
    }
    return _xblockexpression;
  }

  private List<Code.Stmt> search(final EObject query, final VectorCollection collection, final VectorField field, final List<Code.Stmt> prelude, final Code.Expr data, final String metric, final MilvusFilter where, final BoostBlock boost, final Code.Make highlight) {
    List<Code.Stmt> _xblockexpression = null;
    {
      final ShapeSpec shapes = this.shapesOf(query);
      final boolean nativeScore = (ModelUtil.written(query, "scoreForm") && Objects.equals(this.feature(query, "scoreForm"), EScoreForm.NATIVE));
      final LinkedHashMap<String, Code.Expr> knobs = new LinkedHashMap<String, Code.Expr>();
      Code.Ref _ref = new Code.Ref("results");
      final Code.Entries hits = MilvusSchema.kw("results", _ref, "metric", Code.text(metric), "primary_key", Code.text(this.primaryKey(collection)));
      this.sourceKey(hits, collection);
      if (nativeScore) {
        hits.put("native", Code.flag(true));
      }
      if ((shapes != null)) {
        hits.put("exact", Code.flag(true));
      }
      if ((shapes == null)) {
        Object _feature = this.feature(query, "bounds");
        this.bounds(((ScoreBounds) _feature), metric, nativeScore, knobs, hits);
      }
      if ((shapes == null)) {
        this.integers(hits, collection, MilvusShapes.HIT_KEY);
      }
      Code.Text _text = Code.text(collection.getName());
      Code.Items _items = Code.items(Collections.<Code.Expr>unmodifiableList(CollectionLiterals.<Code.Expr>newArrayList(data)));
      Code.Text _text_1 = Code.text(ModelUtil.fieldName(field));
      Code.Expr _xifexpression = null;
      if ((shapes == null)) {
        Object _feature_1 = this.feature(query, "topK");
        _xifexpression = Code.num(((Integer) _feature_1).doubleValue());
      } else {
        _xifexpression = MilvusShapes.window(shapes);
      }
      final Code.Entries args = MilvusSchema.kw(
        "collection_name", _text, 
        "data", _items, 
        "anns_field", _text_1, 
        "limit", _xifexpression);
      boolean _isEmpty = where.isEmpty();
      boolean _not = (!_isEmpty);
      if (_not) {
        args.put("filter", where.code());
      }
      args.put("output_fields", this.fetched(shapes, collection, this.outputFields(collection, query, true)));
      if ((highlight != null)) {
        args.put("highlighter", Code.runtime("lexical_highlighter", highlight.args()));
        Code.Expr _get = highlight.args().get("fields");
        final Function1<Code.Expr, String> _function = (Code.Expr it) -> {
          return ((Code.Text) it).value();
        };
        final List<String> names = ListExtensions.<Code.Expr, String>map(((Code.Items) _get).items(), _function);
        hits.put("highlight", Code.texts(names));
        final List<String> shown = MilvusShapes.names(args.get("output_fields"));
        final Function1<String, Boolean> _function_1 = (String it) -> {
          boolean _contains = shown.contains(it);
          return Boolean.valueOf((!_contains));
        };
        final List<String> hidden = IterableExtensions.<String>toList(IterableExtensions.<String>filter(names, _function_1));
        boolean _isEmpty_1 = hidden.isEmpty();
        boolean _not_1 = (!_isEmpty_1);
        if (_not_1) {
          hits.put("hidden", Code.texts(hidden));
        }
      }
      Object _feature_2 = this.feature(query, "params");
      this.tuning(((SearchParams) _feature_2), this.schema.indexType(field, ModelUtil.servingIndex(collection, field)), knobs, args);
      final Code.Entries searchParams = MilvusSchema.kw("metric_type", Code.text(metric));
      if (((shapes == null) && ModelUtil.written(query, "offset"))) {
        Object _feature_3 = this.feature(query, "offset");
        searchParams.put("offset", Code.num(((Integer) _feature_3).doubleValue()));
      }
      boolean _isEmpty_2 = knobs.isEmpty();
      boolean _not_2 = (!_isEmpty_2);
      if (_not_2) {
        searchParams.put("params", Code.entries(knobs));
      }
      args.put("search_params", searchParams);
      this.partitionNames(args, collection, query);
      Object _feature_4 = this.feature(query, "groupBy");
      final FieldPath groupBy = ((FieldPath) _feature_4);
      final boolean nativeGroups = ((shapes == null) && (groupBy != null));
      if (nativeGroups) {
        args.put("group_by_field", Code.text(MilvusFilter.path(groupBy)));
        boolean _written = ModelUtil.written(query, "groupSize");
        if (_written) {
          Object _feature_5 = this.feature(query, "groupSize");
          args.put("group_size", Code.num(((Integer) _feature_5).doubleValue()));
        }
      }
      if ((groupBy != null)) {
        this.groupLimit(((QueryMethod) query), shapes);
      }
      this.consistency(args, query);
      if (((shapes == null) && (boost != null))) {
        args.put("ranker", this.ranker(boost));
      }
      this.extensions(args, query);
      final List<Code.Stmt> result = CollectionLiterals.<Code.Stmt>newArrayList();
      Iterables.<Code.Stmt>addAll(result, prelude);
      Code.Expr _xifexpression_1 = null;
      if (nativeGroups) {
        _xifexpression_1 = this.grouped(args, collection, groupBy, Code.runtime("hits", hits));
      } else {
        _xifexpression_1 = Code.runtime("hits", hits);
      }
      final Code.Expr rows = _xifexpression_1;
      Code.Call _client = Code.client("search", args);
      Code.Let _let = new Code.Let("results", _client);
      result.add(_let);
      Code.Expr _shaped = this.shaped(shapes, collection, metric, MilvusShapes.HIT_KEY, rows);
      Code.Return _return = new Code.Return(_shaped);
      result.add(_return);
      _xblockexpression = result;
    }
    return _xblockexpression;
  }

  /**
   * The shared result-shape module for a statement that writes a clause it applies (MilvusShapes.moduled, MAPPING.md note 6),
   * else null: the statement keeps its native mapping.
   */
  private ShapeSpec shapesOf(final EObject query) {
    ShapeSpec _xifexpression = null;
    boolean _moduled = MilvusShapes.moduled(((QueryMethod) query));
    if (_moduled) {
      _xifexpression = ShapeSpec.of(((QueryMethod) query));
    } else {
      _xifexpression = null;
    }
    return _xifexpression;
  }

  /**
   * The INT64 fields and arrays of INT64 of the collection on the native path (MAPPING.md note 11): the
   * Node SDK returns 64-bit integers as text, so the TypeScript runtime turns safe integers into numbers and keeps larger
   * ones as text; the Python and Java printers drop the argument (MilvusPrinter.withoutIntegers). The key is left out: the
   * drivers adapt INT64 keys themselves, and a program's keys print as before.
   */
  private void integers(final Code.Entries args, final VectorCollection collection, final String keyName) {
    String _xifexpression = null;
    boolean _isEmpty = keyName.isEmpty();
    if (_isEmpty) {
      _xifexpression = this.primaryKey(collection);
    } else {
      _xifexpression = keyName;
    }
    final Function1<String, Boolean> _function = (String it) -> {
      return Boolean.valueOf((!Objects.equals(it, keyName)));
    };
    final List<String> names = IterableExtensions.<String>toList(IterableExtensions.<String>filter(MilvusShapes.integers(collection, _xifexpression), _function));
    boolean _isEmpty_1 = names.isEmpty();
    boolean _not = (!_isEmpty_1);
    if (_not) {
      args.put("integers", Code.texts(names));
    }
  }

  /**
   * The output fields a statement requests: its own, and with the module the fields and the stored vectors the module reads.
   */
  private Code.Expr fetched(final ShapeSpec shapes, final VectorCollection collection, final Code.Expr output) {
    Code.Expr _xifexpression = null;
    if ((shapes == null)) {
      _xifexpression = output;
    } else {
      _xifexpression = Code.texts(MilvusShapes.fetched(shapes, collection, MilvusShapes.names(output)));
    }
    return _xifexpression;
  }

  /**
   * rt.shape over the candidate window (MAPPING.md note 6): the hits or rows of the statement, the spec, and the stored
   * vectors the candidates carry; without the module the candidates themselves. The diversity field's metric is its index's.
   */
  private Code.Expr shaped(final ShapeSpec shapes, final VectorCollection collection, final String metric, final String keyField, final Code.Expr candidates) {
    Code.Call _xblockexpression = null;
    {
      if ((shapes == null)) {
        return candidates;
      }
      final String diversity = shapes.diversityField();
      String milvusMetric = metric;
      if ((diversity != null)) {
        final Function1<VectorField, Boolean> _function = (VectorField candidate) -> {
          String _fieldName = ModelUtil.fieldName(candidate);
          return Boolean.valueOf(Objects.equals(_fieldName, diversity));
        };
        final VectorField diversityField = IterableExtensions.<VectorField>findFirst(ModelUtil.vectorFields(collection), _function);
        milvusMetric = this.schema.metric(collection, diversityField, ModelUtil.vectorIndex(collection, diversityField));
      }
      _xblockexpression = Code.runtime("shape", MilvusSchema.kw("candidates", candidates, "spec", MilvusShapes.spec(shapes, collection, keyField, milvusMetric), 
        "vectors", Code.texts(MilvusShapes.carried(shapes, collection))));
    }
    return _xblockexpression;
  }

  protected List<Code.Stmt> _body(final HybridSearch it) {
    List<Code.Stmt> _xblockexpression = null;
    {
      this.reject(it, "asOf", "cursor", "withTotal", "explain", "bounds", "params");
      Reranker _reranker = it.getReranker();
      boolean _tripleNotEquals = (_reranker != null);
      if (_tripleNotEquals) {
        throw Unsupported.of(("the \'rerank\' clause; " + MilvusStatements.NO_MODELS));
      }
      final ShapeSpec shapes = this.shapesOf(it);
      final List<Code.Stmt> prelude = CollectionLiterals.<Code.Stmt>newArrayList();
      final List<Code.Expr> requests = CollectionLiterals.<Code.Expr>newArrayList();
      final List<Double> weights = this.legWeights(it);
      int _topK = it.getTopK();
      int _xifexpression = (int) 0;
      boolean _written = ModelUtil.written(it, "offset");
      if (_written) {
        _xifexpression = it.getOffset();
      } else {
        _xifexpression = 0;
      }
      final int window = (_topK + _xifexpression);
      final List<Code.Expr> texts = CollectionLiterals.<Code.Expr>newArrayList();
      Code.Make pass = null;
      int index = 0;
      EList<HybridLeg> _legs = it.getLegs();
      for (final HybridLeg leg : _legs) {
        {
          index = (index + 1);
          final MilvusFilter where = this.scopedFilter(it.getCollection(), it.getFilter(), it.getNamespace(), it.getTenant());
          boolean _matched = false;
          if (leg instanceof VectorLeg) {
            _matched=true;
            this.reject(leg, "exact");
            final VectorField field = this.searchField(it.getCollection(), ((VectorLeg)leg).getVectorField());
            QueryInput _elvis = null;
            QueryInput _input = ((VectorLeg)leg).getInput();
            if (_input != null) {
              _elvis = _input;
            } else {
              QueryInput _input_1 = it.getInput();
              _elvis = _input_1;
            }
            final Code.Expr data = this.queryData(_elvis, it.getCollection(), field, ("query_vector_" + Integer.valueOf(index)), prelude);
            where.where(((VectorLeg)leg).getFilter());
            String _xifexpression_1 = null;
            boolean _written_1 = ModelUtil.written(leg, "metric");
            if (_written_1) {
              _xifexpression_1 = this.schema.metricName(((VectorLeg)leg).getMetric());
            } else {
              _xifexpression_1 = this.schema.metric(it.getCollection(), field, ModelUtil.vectorIndex(it.getCollection(), field));
            }
            final String metric = _xifexpression_1;
            final LinkedHashMap<String, Code.Expr> knobs = new LinkedHashMap<String, Code.Expr>();
            if (((((VectorLeg)leg).getBounds() != null) && ModelUtil.written(((VectorLeg)leg).getBounds(), "max"))) {
              throw Unsupported.of(MilvusStatements.LEG_MAX);
            }
            this.bounds(((VectorLeg)leg).getBounds(), metric, false, knobs, Code.entries());
            final Code.Entries unused = Code.entries();
            this.tuning(((VectorLeg)leg).getParams(), this.schema.indexType(field, ModelUtil.servingIndex(it.getCollection(), field)), knobs, unused);
            boolean _has = unused.has("timeout");
            if (_has) {
              throw Unsupported.of("per-leg timeouts");
            }
            knobs.putAll(this.schema.extValues(leg));
            Code.Make _request = this.request(data, field, metric, knobs, ((VectorLeg)leg).getLegLimit(), ModelUtil.written(leg, "legLimit"), window, where);
            requests.add(_request);
            if (((pass == null) && Objects.equals(((Code.Text) ((Code.Make) data).args().get("kind")).value(), "dense"))) {
              pass = Code.make("Pass", MilvusSchema.kw("field", Code.text(ModelUtil.fieldName(field)), "vector", ((Code.Make) data).args().get("value"), "metric", Code.text(metric)));
            }
          }
          if (!_matched) {
            if (leg instanceof KeywordLeg) {
              _matched=true;
              this.reject(leg, "minShouldMatch");
              QueryInput _elvis = null;
              QueryInput _input = ((KeywordLeg)leg).getInput();
              if (_input != null) {
                _elvis = _input;
              } else {
                QueryInput _input_1 = it.getInput();
                _elvis = _input_1;
              }
              final QueryInput text = _elvis;
              if (((text == null) || (!Objects.equals(text.getKind(), EQueryInputMode.TEXT)))) {
                throw Unsupported.of("keyword leg without text input");
              }
              final Function1<SearchFieldRef, Field> _function = (SearchFieldRef it_1) -> {
                return it_1.getField();
              };
              final Function function = this.bm25Function(it.getCollection(), ListExtensions.<SearchFieldRef, Field>map(((KeywordLeg)leg).getSearchFields(), _function));
              where.where(((KeywordLeg)leg).getFilter());
              Field _xifexpression_1 = null;
              boolean _isEmpty = ((KeywordLeg)leg).getSearchFields().isEmpty();
              if (_isEmpty) {
                _xifexpression_1 = IterableExtensions.<Field>head(function.getInputs());
              } else {
                _xifexpression_1 = IterableExtensions.<SearchFieldRef>head(((KeywordLeg)leg).getSearchFields()).getField();
              }
              String _fieldName = ModelUtil.fieldName(_xifexpression_1);
              Literal _value = text.getValue();
              ETextQueryType _xifexpression_2 = null;
              boolean _written_1 = ModelUtil.written(leg, "textQueryType");
              if (_written_1) {
                _xifexpression_2 = ((KeywordLeg)leg).getTextQueryType();
              } else {
                _xifexpression_2 = ETextQueryType.MATCH;
              }
              this.textMatch(where, _fieldName, _value, _xifexpression_2, (ModelUtil.written(leg, "matchOperator") && Objects.equals(((KeywordLeg)leg).getMatchOperator(), EMatchOperator.AND)), null);
              Code.Make _vector = MilvusStatements.vector("text", Literals.of(text.getValue()));
              Field _head = IterableExtensions.<Field>head(function.getOutputs());
              LinkedHashMap<String, Code.Expr> _linkedHashMap = new LinkedHashMap<String, Code.Expr>();
              Code.Make _request = this.request(_vector, ((VectorField) _head), "BM25", _linkedHashMap, ((KeywordLeg)leg).getLegLimit(), ModelUtil.written(leg, "legLimit"), window, where);
              requests.add(_request);
              Code.Expr _of = Literals.of(text.getValue());
              texts.add(_of);
            }
          }
        }
      }
      Code.Text _text = Code.text(it.getCollection().getName());
      Code.Items _items = Code.items(requests);
      Code.Make _fusion = this.fusion(it, weights);
      Code.Expr _xifexpression_1 = null;
      if ((shapes == null)) {
        _xifexpression_1 = Code.num(it.getTopK());
      } else {
        _xifexpression_1 = MilvusShapes.window(shapes);
      }
      final Code.Entries args = MilvusSchema.kw(
        "collection_name", _text, 
        "reqs", _items, 
        "ranker", _fusion, 
        "limit", _xifexpression_1, 
        "output_fields", this.fetched(shapes, it.getCollection(), this.outputFields(it.getCollection(), it, true)));
      if (((shapes == null) && ModelUtil.written(it, "offset"))) {
        args.put("offset", Code.num(it.getOffset()));
      }
      final boolean nativeGroups = ((shapes == null) && (it.getGroupBy() != null));
      if (nativeGroups) {
        args.put("group_by_field", Code.text(MilvusFilter.path(it.getGroupBy())));
        boolean _written_1 = ModelUtil.written(it, "groupSize");
        if (_written_1) {
          args.put("group_size", Code.num(it.getGroupSize()));
        }
      }
      FieldPath _groupBy = it.getGroupBy();
      boolean _tripleNotEquals_1 = (_groupBy != null);
      if (_tripleNotEquals_1) {
        this.groupLimit(it, shapes);
      }
      this.partitionNames(args, it.getCollection(), it);
      this.consistency(args, it);
      this.extensions(args, it);
      final List<Code.Stmt> result = CollectionLiterals.<Code.Stmt>newArrayList();
      Code.Ref _ref = new Code.Ref("results");
      final Code.Entries hits = MilvusSchema.kw("results", _ref, "metric", Code.text("FUSED"), "native", Code.flag(true), "primary_key", Code.text(this.primaryKey(it.getCollection())));
      this.sourceKey(hits, it.getCollection());
      if ((shapes != null)) {
        hits.put("exact", Code.flag(true));
      }
      if ((shapes == null)) {
        this.integers(hits, it.getCollection(), MilvusShapes.HIT_KEY);
      }
      final Code.Expr fused = this.highlighted(it, texts, pass, Code.runtime("hits", hits));
      Code.Expr _xifexpression_2 = null;
      if (nativeGroups) {
        _xifexpression_2 = this.grouped(args, it.getCollection(), it.getGroupBy(), fused);
      } else {
        _xifexpression_2 = fused;
      }
      final Code.Expr rows = _xifexpression_2;
      Iterables.<Code.Stmt>addAll(result, prelude);
      Code.Call _client = Code.client("hybrid_search", args);
      Code.Let _let = new Code.Let("results", _client);
      result.add(_let);
      Code.Expr _shaped = this.shaped(shapes, it.getCollection(), "FUSED", MilvusShapes.HIT_KEY, rows);
      Code.Return _return = new Code.Return(_shaped);
      result.add(_return);
      _xblockexpression = result;
    }
    return _xblockexpression;
  }

  /**
   * Reports from which records a grouped search forms its groups (MAPPING.md note 18).
   */
  private void groupLimit(final QueryMethod query, final ShapeSpec shapes) {
    final int groups = GroupWindow.groups(query);
    if ((shapes != null)) {
      GroupWindow.nearest(query, (10 * groups));
    } else {
      int _hits = GroupWindow.hits(query);
      int _multiply = (3 * _hits);
      int _max = Math.max(_multiply, (10 * groups));
      String _plus = ("a Milvus server ends its index scan once it has the groups, so a group may hold fewer hits than its size, and Milvus Lite forms the groups from the nearest " + Integer.valueOf(_max));
      String _plus_1 = (_plus + " records");
      GroupWindow.report(query, _plus_1);
    }
  }

  /**
   * The groups of a native group-by. Milvus returns the hits of every group in one list, so the runtime collects them by the
   * value of the group field; the search fetches that field, and the hits drop it when the output does not name it.
   */
  private Code.Expr grouped(final Code.Entries args, final VectorCollection collection, final FieldPath groupBy, final Code.Expr hits) {
    Code.Call _xblockexpression = null;
    {
      final List<String> path = CollectionLiterals.<String>newArrayList();
      String _rawPath = groupBy.getRawPath();
      boolean _tripleNotEquals = (_rawPath != null);
      if (_tripleNotEquals) {
        String[] _split = groupBy.getRawPath().split("\\.");
        Iterables.<String>addAll(path, ((Iterable<? extends String>)Conversions.doWrapArray(_split)));
      } else {
        String _fieldName = ModelUtil.fieldName(groupBy.getField());
        path.add(_fieldName);
        final Function1<Field, String> _function = (Field it) -> {
          return ModelUtil.fieldName(it);
        };
        List<String> _map = ListExtensions.<Field, String>map(groupBy.getSubFields(), _function);
        Iterables.<String>addAll(path, _map);
      }
      final String field = IterableExtensions.<String>head(path);
      List<String> _xifexpression = null;
      String _primaryKey = this.primaryKey(collection);
      boolean _equals = Objects.equals(field, _primaryKey);
      if (_equals) {
        _xifexpression = Collections.<String>unmodifiableList(CollectionLiterals.<String>newArrayList(MilvusShapes.HIT_KEY));
      } else {
        _xifexpression = path;
      }
      final Code.Entries result = MilvusSchema.kw("hits", hits, "path", Code.texts(_xifexpression));
      final List<String> fetched = MilvusShapes.names(args.get("output_fields"));
      boolean _contains = fetched.contains(field);
      boolean _not = (!_contains);
      if (_not) {
        args.put("output_fields", Code.texts(IterableExtensions.<String>toList(Iterables.<String>concat(fetched, Collections.<String>unmodifiableList(CollectionLiterals.<String>newArrayList(field))))));
        result.put("hidden", Code.flag(true));
      }
      _xblockexpression = Code.runtime("grouped", result);
    }
    return _xblockexpression;
  }

  /**
   * The fused hits with the fragments of the 'highlight' clause (MAPPING.md note 12): a hybrid request has no highlighter,
   * so rt.highlight_hits searches the dense field of the first dense vector leg once more, filtered to the fused keys, with
   * the query texts of the keyword legs.
   */
  private Code.Expr highlighted(final HybridSearch search, final List<Code.Expr> texts, final Code.Make pass, final Code.Expr fused) {
    Code.Call _xblockexpression = null;
    {
      boolean _isEmpty = search.getHighlighted().isEmpty();
      if (_isEmpty) {
        return fused;
      }
      this.keyedLookup(search.getCollection(), "the \'highlight\' clause of a hybrid search (its highlight pass filters the fused hits by key)");
      boolean _isEmpty_1 = texts.isEmpty();
      if (_isEmpty_1) {
        throw Unsupported.of(MilvusStatements.HIGHLIGHT_WITHOUT_TEXT);
      }
      if ((pass == null)) {
        throw Unsupported.of(MilvusStatements.HIGHLIGHT_WITHOUT_VECTOR_LEG);
      }
      final Code.Make marker = this.highlighter(search.getCollection(), search.getHighlighted(), texts);
      final Code.Entries args = MilvusSchema.kw("collection_name", Code.text(search.getCollection().getName()), "rows", fused, "primary_key", Code.text(this.primaryKey(search.getCollection())));
      args.entries().putAll(pass.args().entries());
      args.entries().putAll(marker.args().entries());
      _xblockexpression = Code.runtime("highlight_hits", args);
    }
    return _xblockexpression;
  }

  private Code.Make request(final Code.Expr data, final VectorField field, final String metric, final Map<String, Code.Expr> knobs, final int legLimit, final boolean limited, final int window, final MilvusFilter where) {
    Code.Make _xblockexpression = null;
    {
      final Code.Entries param = MilvusSchema.kw("metric_type", Code.text(metric));
      boolean _isEmpty = knobs.isEmpty();
      boolean _not = (!_isEmpty);
      if (_not) {
        param.put("params", Code.entries(knobs));
      }
      int _xifexpression = (int) 0;
      if (limited) {
        _xifexpression = legLimit;
      } else {
        _xifexpression = window;
      }
      final Code.Entries args = MilvusSchema.kw(
        "data", Code.items(Collections.<Code.Expr>unmodifiableList(CollectionLiterals.<Code.Expr>newArrayList(data))), 
        "anns_field", Code.text(ModelUtil.fieldName(field)), 
        "param", param, 
        "limit", Code.num(_xifexpression));
      boolean _isEmpty_1 = where.isEmpty();
      boolean _not_1 = (!_isEmpty_1);
      if (_not_1) {
        args.put("expr", where.code());
      }
      _xblockexpression = Code.make("AnnRequest", args);
    }
    return _xblockexpression;
  }

  private Code.Make fusion(final HybridSearch search, final List<Double> weights) {
    Code.Make _xblockexpression = null;
    {
      EFusionType _xifexpression = null;
      boolean _written = ModelUtil.written(search, "fusion");
      if (_written) {
        _xifexpression = search.getFusion();
      } else {
        _xifexpression = EFusionType.RRF;
      }
      final EFusionType kind = _xifexpression;
      Code.Make _switchResult = null;
      if (kind != null) {
        switch (kind) {
          case RRF:
            Code.Make _xblockexpression_1 = null;
            {
              final Code.Entries args = MilvusSchema.kw("strategy", Code.text("rrf"));
              boolean _written_1 = ModelUtil.written(search, "fusionConstant");
              if (_written_1) {
                args.put("k", Code.num(search.getFusionConstant()));
              }
              _xblockexpression_1 = Code.make("Ranker", args);
            }
            _switchResult = _xblockexpression_1;
            break;
          default:
            Code.Make _xblockexpression_2 = null;
            {
              final Function1<Double, Code.Num> _function = (Double it) -> {
                return Code.num((it).doubleValue());
              };
              final Code.Entries args = MilvusSchema.kw("strategy", Code.text("weighted"), "weights", Code.items(ListExtensions.<Double, Code.Num>map(weights, _function)));
              boolean _equals = Objects.equals(kind, EFusionType.RELATIVE_SCORE);
              if (_equals) {
                args.put("norm_score", Code.flag(true));
                Concealments.concealed(search, "fusion", "Milvus normalizes each leg score by its arctangent, not by the least and the greatest score of the leg");
              }
              _xblockexpression_2 = Code.make("Ranker", args);
            }
            _switchResult = _xblockexpression_2;
            break;
        }
      } else {
        Code.Make _xblockexpression_2 = null;
        {
          final Function1<Double, Code.Num> _function = (Double it) -> {
            return Code.num((it).doubleValue());
          };
          final Code.Entries args = MilvusSchema.kw("strategy", Code.text("weighted"), "weights", Code.items(ListExtensions.<Double, Code.Num>map(weights, _function)));
          boolean _equals = Objects.equals(kind, EFusionType.RELATIVE_SCORE);
          if (_equals) {
            args.put("norm_score", Code.flag(true));
            Concealments.concealed(search, "fusion", "Milvus normalizes each leg score by its arctangent, not by the least and the greatest score of the leg");
          }
          _xblockexpression_2 = Code.make("Ranker", args);
        }
        _switchResult = _xblockexpression_2;
      }
      _xblockexpression = _switchResult;
    }
    return _xblockexpression;
  }

  /**
   * The weights of the legs: alpha for the first and the rest for the second, the written weights, or 1 each.
   */
  private List<Double> legWeights(final HybridSearch search) {
    List<Double> _xblockexpression = null;
    {
      final Function1<HybridLeg, Boolean> _function = (HybridLeg leg) -> {
        return Boolean.valueOf(ModelUtil.written(leg, "weight"));
      };
      final int weighted = IterableExtensions.size(IterableExtensions.<HybridLeg>filter(search.getLegs(), _function));
      if (((!ModelUtil.written(search, "fusion")) || Objects.equals(search.getFusion(), EFusionType.RRF))) {
        if (((weighted > 0) || ModelUtil.written(search, "alpha"))) {
          throw Unsupported.of("leg weights or alpha with rrf fusion, which is unweighted");
        }
        final Function1<HybridLeg, Double> _function_1 = (HybridLeg it) -> {
          return Double.valueOf(1.0);
        };
        return IterableExtensions.<Double>toList(ListExtensions.<HybridLeg, Double>map(search.getLegs(), _function_1));
      }
      boolean _written = ModelUtil.written(search, "alpha");
      if (_written) {
        if ((((search.getLegs().size() != 2) || (!(IterableExtensions.<HybridLeg>head(search.getLegs()) instanceof VectorLeg))) || (weighted > 0))) {
          throw Unsupported.of("alpha on other than one vector leg followed by one other leg without weights");
        }
        double _alpha = search.getAlpha();
        double _doubleValue = BigDecimal.ONE.subtract(BigDecimal.valueOf(search.getAlpha())).doubleValue();
        return Collections.<Double>unmodifiableList(CollectionLiterals.<Double>newArrayList(Double.valueOf(_alpha), Double.valueOf(_doubleValue)));
      }
      if ((weighted == 0)) {
        final Function1<HybridLeg, Double> _function_2 = (HybridLeg it) -> {
          return Double.valueOf(1.0);
        };
        return IterableExtensions.<Double>toList(ListExtensions.<HybridLeg, Double>map(search.getLegs(), _function_2));
      }
      int _size = search.getLegs().size();
      boolean _notEquals = (weighted != _size);
      if (_notEquals) {
        throw Unsupported.of("weights on some hybrid legs only");
      }
      final Function1<HybridLeg, Double> _function_3 = (HybridLeg leg) -> {
        Object _feature = this.feature(leg, "weight");
        return ((Double) _feature);
      };
      _xblockexpression = IterableExtensions.<Double>toList(ListExtensions.<HybridLeg, Double>map(search.getLegs(), _function_3));
    }
    return _xblockexpression;
  }

  protected List<Code.Stmt> _body(final RecommendSearch it) {
    List<Code.Stmt> _xblockexpression = null;
    {
      this.keyedLookup(it.getCollection(), "a recommend search (it reads its examples by key)");
      this.reject(it, "asOf", "cursor", "withTotal", "explain", "prefetches");
      boolean _isEmpty = it.getHighlighted().isEmpty();
      boolean _not = (!_isEmpty);
      if (_not) {
        throw Unsupported.of(MilvusStatements.HIGHLIGHT_WITHOUT_TEXT);
      }
      Reranker _reranker = it.getReranker();
      boolean _tripleNotEquals = (_reranker != null);
      if (_tripleNotEquals) {
        throw Unsupported.of(MilvusStatements.RERANK_WITHOUT_TEXT);
      }
      final VectorField field = this.searchField(it.getCollection(), it.getVectorField());
      final Function1<Literal, Code.Expr> _function = (Literal it_1) -> {
        return MilvusNumbers.of(it_1);
      };
      final Code.Entries examples = MilvusSchema.kw("positives", Code.items(ListExtensions.<Literal, Code.Expr>map(it.getPositives(), _function)));
      boolean _isEmpty_1 = it.getNegatives().isEmpty();
      boolean _not_1 = (!_isEmpty_1);
      if (_not_1) {
        final Function1<Literal, Code.Expr> _function_1 = (Literal it_1) -> {
          return MilvusNumbers.of(it_1);
        };
        examples.put("negatives", Code.items(ListExtensions.<Literal, Code.Expr>map(it.getNegatives(), _function_1)));
      }
      VectorCollection _elvis = null;
      VectorCollection _lookupCollection = it.getLookupCollection();
      if (_lookupCollection != null) {
        _elvis = _lookupCollection;
      } else {
        VectorCollection _collection = it.getCollection();
        _elvis = _collection;
      }
      final Code.Entries args = MilvusSchema.kw("collection_name", Code.text(_elvis.getName()), "field", Code.text(ModelUtil.fieldName(field)));
      args.entries().putAll(examples.entries());
      final MilvusFilter where = this.scopedFilter(it.getCollection(), it.getFilter(), it.getNamespace(), it.getTenant());
      EList<Literal> _positives = it.getPositives();
      EList<Literal> _negatives = it.getNegatives();
      final Function1<Literal, Boolean> _function_2 = (Literal it_1) -> {
        return Boolean.valueOf((!(it_1 instanceof ListLit)));
      };
      boolean _exists = IterableExtensions.<Literal>exists(Iterables.<Literal>concat(_positives, _negatives), _function_2);
      if (_exists) {
        String _primaryKey = this.primaryKey(it.getCollection());
        String _plus = (_primaryKey + " not in ");
        String _placeholder = where.placeholder("examples", Code.runtime("example_ids", examples));
        String _plus_1 = (_plus + _placeholder);
        where.add(_plus_1);
      }
      Code.Call _runtime = Code.runtime("recommend_vector", args);
      Code.Let _let = new Code.Let("query_vector", _runtime);
      final List<Code.Stmt> prelude = CollectionLiterals.<Code.Stmt>newArrayList(((Code.Stmt) _let));
      String _denseKind = MilvusStatements.denseKind(field);
      Code.Ref _ref = new Code.Ref("query_vector");
      _xblockexpression = this.search(it, it.getCollection(), field, prelude, MilvusStatements.vector(_denseKind, _ref), 
        this.schema.metric(it.getCollection(), field, ModelUtil.vectorIndex(it.getCollection(), field)), where, it.getBoost(), null);
    }
    return _xblockexpression;
  }

  protected List<Code.Stmt> _body(final GetById it) {
    List<Code.Stmt> _xblockexpression = null;
    {
      this.reject(it, "asOf");
      final Function1<Literal, Code.Expr> _function = (Literal it_1) -> {
        return MilvusNumbers.of(it_1);
      };
      VectorCollection _collection = it.getCollection();
      ExternalSource _external = it.getCollection().getExternal();
      boolean _tripleNotEquals = (_external != null);
      final Code.Entries args = MilvusSchema.kw("collection_name", Code.text(it.getCollection().getName()), "ids", Code.items(ListExtensions.<Literal, Code.Expr>map(it.getIds(), _function)), 
        "output_fields", this.outputFields(_collection, it, _tripleNotEquals));
      this.partitionNames(args, it.getCollection(), it);
      this.consistency(args, it);
      this.integers(args, it.getCollection(), this.sourceKeyName(it.getCollection()));
      this.sourceKey(args, it.getCollection());
      Code.Call _runtime = Code.runtime("get_rows", args);
      Code.Return _return = new Code.Return(_runtime);
      _xblockexpression = Collections.<Code.Stmt>unmodifiableList(CollectionLiterals.<Code.Stmt>newArrayList(_return));
    }
    return _xblockexpression;
  }

  protected List<Code.Stmt> _body(final Count it) {
    List<Code.Stmt> _xblockexpression = null;
    {
      this.reject(it, "asOf");
      final MilvusFilter where = this.scopedFilter(it.getCollection(), it.getFilter(), it.getNamespace(), it.getTenant());
      final Code.Entries args = MilvusSchema.kw("collection_name", Code.text(it.getCollection().getName()));
      boolean _isEmpty = where.isEmpty();
      boolean _not = (!_isEmpty);
      if (_not) {
        args.put("filter", where.code());
      }
      this.partitionNames(args, it.getCollection(), it);
      this.consistency(args, it);
      Code.Call _runtime = Code.runtime("count", args);
      Code.Return _return = new Code.Return(_runtime);
      _xblockexpression = Collections.<Code.Stmt>unmodifiableList(CollectionLiterals.<Code.Stmt>newArrayList(_return));
    }
    return _xblockexpression;
  }

  protected List<Code.Stmt> _body(final Scroll it) {
    List<Code.Stmt> _xblockexpression = null;
    {
      this.reject(it, "cursor", "sliceIndex", "asOf");
      final ShapeSpec shapes = this.shapesOf(it);
      final MilvusFilter where = this.scopedFilter(it.getCollection(), it.getFilter(), it.getNamespace(), it.getTenant());
      final Code.Entries args = MilvusSchema.kw("collection_name", Code.text(it.getCollection().getName()));
      boolean _isEmpty = where.isEmpty();
      boolean _not = (!_isEmpty);
      if (_not) {
        args.put("filter", where.code());
      }
      VectorCollection _collection = it.getCollection();
      ExternalSource _external = it.getCollection().getExternal();
      boolean _tripleNotEquals = (_external != null);
      args.put("output_fields", this.fetched(shapes, it.getCollection(), this.outputFields(_collection, it, _tripleNotEquals)));
      if (((shapes == null) && ModelUtil.written(it, "scrollLimit"))) {
        args.put("limit", Code.num(it.getScrollLimit()));
      }
      if (((shapes == null) && ModelUtil.written(it, "offset"))) {
        args.put("offset", Code.num(it.getOffset()));
      }
      this.partitionNames(args, it.getCollection(), it);
      this.consistency(args, it);
      this.sourceKey(args, it.getCollection());
      if ((shapes == null)) {
        this.integers(args, it.getCollection(), this.sourceKeyName(it.getCollection()));
      }
      Code.Expr _shaped = this.shaped(shapes, it.getCollection(), null, this.primaryKey(it.getCollection()), Code.runtime("scroll", args));
      Code.Return _return = new Code.Return(_shaped);
      _xblockexpression = Collections.<Code.Stmt>unmodifiableList(CollectionLiterals.<Code.Stmt>newArrayList(_return));
    }
    return _xblockexpression;
  }

  /**
   * An exact sample of n records: the runtime reads the matching primary keys and draws n uniformly (or takes the first
   * n in key order). Milvus RANDOM_SAMPLE(ratio) keeps an approximate fraction, not a count.
   */
  protected List<Code.Stmt> _body(final Sample it) {
    List<Code.Stmt> _xblockexpression = null;
    {
      this.keyedLookup(it.getCollection(), "a sample (it draws keys)");
      this.reject(it, "asOf");
      final MilvusFilter where = this.scopedFilter(it.getCollection(), it.getFilter(), it.getNamespace(), it.getTenant());
      final Code.Entries args = MilvusSchema.kw("collection_name", Code.text(it.getCollection().getName()), "primary_key", Code.text(this.primaryKey(it.getCollection())), "size", Code.num(it.getSampleSize()));
      if ((ModelUtil.written(it, "method") && Objects.equals(it.getMethod(), ESampleMethod.FIRST))) {
        args.put("first", Code.flag(true));
      }
      boolean _isEmpty = where.isEmpty();
      boolean _not = (!_isEmpty);
      if (_not) {
        args.put("filter", where.code());
      }
      args.put("output_fields", this.outputFields(it.getCollection(), it));
      this.partitionNames(args, it.getCollection(), it);
      this.consistency(args, it);
      this.integers(args, it.getCollection(), this.primaryKey(it.getCollection()));
      Code.Call _runtime = Code.runtime("sample_rows", args);
      Code.Return _return = new Code.Return(_runtime);
      _xblockexpression = Collections.<Code.Stmt>unmodifiableList(CollectionLiterals.<Code.Stmt>newArrayList(_return));
    }
    return _xblockexpression;
  }

  protected List<Code.Stmt> _body(final GenerativeSearch it) {
    throw Unsupported.of(("generative search; " + MilvusStatements.NO_GENERATION));
  }

  protected List<Code.Stmt> _body(final DistanceMatrix it) {
    List<Code.Stmt> _xblockexpression = null;
    {
      this.keyedLookup(it.getCollection(), "a distance matrix (it reads records by key)");
      this.reject(it, "asOf");
      final VectorField field = this.searchField(it.getCollection(), it.getVectorField());
      final MilvusFilter where = this.scopedFilter(it.getCollection(), it.getFilter(), it.getNamespace(), it.getTenant());
      final Code.Entries args = MilvusSchema.kw("collection_name", Code.text(it.getCollection().getName()), "field", Code.text(ModelUtil.fieldName(field)), 
        "metric", Code.text(this.schema.metric(it.getCollection(), field, ModelUtil.vectorIndex(it.getCollection(), field))), 
        "primary_key", Code.text(this.primaryKey(it.getCollection())));
      boolean _written = ModelUtil.written(it, "sampleSize");
      if (_written) {
        args.put("sample", Code.num(it.getSampleSize()));
      }
      boolean _written_1 = ModelUtil.written(it, "matrixLimit");
      if (_written_1) {
        args.put("limit", Code.num(it.getMatrixLimit()));
      }
      boolean _isEmpty = where.isEmpty();
      boolean _not = (!_isEmpty);
      if (_not) {
        args.put("filter", where.code());
      }
      this.consistency(args, it);
      Code.Call _runtime = Code.runtime("distance_matrix", args);
      Code.Return _return = new Code.Return(_runtime);
      _xblockexpression = Collections.<Code.Stmt>unmodifiableList(CollectionLiterals.<Code.Stmt>newArrayList(_return));
    }
    return _xblockexpression;
  }

  protected List<Code.Stmt> _body(final BatchQuery it) {
    List<Code.Stmt> _xblockexpression = null;
    {
      final List<Code.Expr> calls = CollectionLiterals.<Code.Expr>newArrayList();
      final String owner = this.current;
      int index = 0;
      EList<QueryMethod> _queries = it.getQueries();
      for (final QueryMethod query : _queries) {
        {
          final String name = ((owner + "_query_") + Integer.valueOf(index));
          this.current = name;
          List<String> _parameterNames = ModelUtil.parameterNames(query);
          List<Code.Stmt> _body = this.body(query);
          ArrayList<String> _newArrayList = CollectionLiterals.<String>newArrayList();
          ArrayList<String> _newArrayList_1 = CollectionLiterals.<String>newArrayList();
          Program.Method _method = new Program.Method(name, _parameterNames, _body, _newArrayList, _newArrayList_1, true);
          this.helpers.add(_method);
          Code.Call _self = Code.self(name);
          calls.add(_self);
          index = (index + 1);
        }
      }
      this.current = owner;
      Code.Items _items = Code.items(calls);
      Code.Return _return = new Code.Return(_items);
      _xblockexpression = Collections.<Code.Stmt>unmodifiableList(CollectionLiterals.<Code.Stmt>newArrayList(_return));
    }
    return _xblockexpression;
  }

  protected List<Code.Stmt> _body(final Method it) {
    String _name = it.eClass().getName();
    String _plus = (MilvusStatements.NOT_MAPPED + _name);
    throw Unsupported.of(_plus);
  }

  private static Code.Stmt run(final Code.Expr expr) {
    return new Code.Run(expr);
  }

  private static Code.Make vector(final String kind, final Code.Expr value) {
    return Code.make("Vector", MilvusSchema.kw("kind", Code.text(kind), "value", value));
  }

  private static String denseKind(final VectorField field) {
    String _switchResult = null;
    EVectorDType _type = field.getType();
    if (_type != null) {
      switch (_type) {
        case SPARSE_FLOAT_VECTOR:
          _switchResult = "sparse";
          break;
        case BINARY_VECTOR:
          _switchResult = "binary";
          break;
        default:
          _switchResult = "dense";
          break;
      }
    } else {
      _switchResult = "dense";
    }
    return _switchResult;
  }

  /**
   * Raises for the first written clause, with the reason Milvus cannot express it.
   */
  private void reject(final EObject statement, final String... features) {
    for (final String feature : features) {
      boolean _written = ModelUtil.written(statement, feature);
      if (_written) {
        String _elvis = null;
        String _get = MilvusStatements.CLAUSES.get(feature);
        if (_get != null) {
          _elvis = _get;
        } else {
          _elvis = feature;
        }
        String _plus = ("the \'" + _elvis);
        final String clause = (_plus + "\' clause");
        final String reason = MilvusStatements.REASONS.get(feature);
        String _xifexpression = null;
        if ((reason == null)) {
          _xifexpression = "";
        } else {
          _xifexpression = ("; " + reason);
        }
        String _plus_1 = (clause + _xifexpression);
        throw Unsupported.of(_plus_1);
      }
    }
  }

  private Object feature(final EObject object, final String name) {
    Object _xblockexpression = null;
    {
      final EStructuralFeature feature = object.eClass().getEStructuralFeature(name);
      Object _xifexpression = null;
      if ((feature == null)) {
        _xifexpression = null;
      } else {
        _xifexpression = object.eGet(feature);
      }
      _xblockexpression = _xifexpression;
    }
    return _xblockexpression;
  }

  private VectorField searchField(final VectorCollection collection, final VectorField explicit) {
    VectorField _xblockexpression = null;
    {
      if ((explicit != null)) {
        return explicit;
      }
      final Function1<VectorField, Boolean> _function = (VectorField it) -> {
        boolean _xblockexpression_1 = false;
        {
          final Function function = ModelUtil.producingFunction(collection, it);
          _xblockexpression_1 = ((function == null) || (!Objects.equals(function.getType(), EFunctionType.BM25)));
        }
        return Boolean.valueOf(_xblockexpression_1);
      };
      final List<VectorField> candidates = IterableExtensions.<VectorField>toList(IterableExtensions.<VectorField>filter(ModelUtil.vectorFields(collection), _function));
      int _size = candidates.size();
      boolean _notEquals = (_size != 1);
      if (_notEquals) {
        throw Unsupported.of("choosing among several vector fields; add \'using <field>\'");
      }
      _xblockexpression = IterableExtensions.<VectorField>head(candidates);
    }
    return _xblockexpression;
  }

  private Function bm25Function(final VectorCollection collection, final List<Field> fields) {
    Function _xblockexpression = null;
    {
      int _size = fields.size();
      boolean _greaterThan = (_size > 1);
      if (_greaterThan) {
        throw Unsupported.of("a keyword search over several fields; a Milvus BM25 search reads the one sparse field that a bm25 function writes for one text field. Search one field, or fuse one keyword leg per field in a hybrid search");
      }
      final Function1<Function, Boolean> _function = (Function it) -> {
        return Boolean.valueOf((Objects.equals(it.getType(), EFunctionType.BM25) && (fields.isEmpty() || IterableExtensions.<Field>exists(it.getInputs(), ((Function1<Field, Boolean>) (Field it_1) -> {
          return Boolean.valueOf(fields.contains(it_1));
        })))));
      };
      final Function function = IterableExtensions.<Function>findFirst(collection.getFunctions(), _function);
      if ((function == null)) {
        throw Unsupported.of("keyword search without a bm25 function on the searched fields");
      }
      _xblockexpression = function;
    }
    return _xblockexpression;
  }

  private Code.Expr queryData(final QueryInput input, final VectorCollection collection, final VectorField field, final String variable, final List<Code.Stmt> prelude) {
    Code.Make _xblockexpression = null;
    {
      if ((input == null)) {
        throw Unsupported.of("a vector query without input");
      }
      Code.Make _switchResult = null;
      EQueryInputMode _kind = input.getKind();
      if (_kind != null) {
        switch (_kind) {
          case VECTOR:
            _switchResult = MilvusStatements.vector(MilvusStatements.denseKind(field), Literals.of(input.getValue()));
            break;
          case SPARSE_VECTOR:
            _switchResult = MilvusStatements.vector("sparse", Literals.of(input.getValue()));
            break;
          case TEXT:
            Code.Make _xblockexpression_1 = null;
            {
              Function _producingFunction = ModelUtil.producingFunction(collection, field);
              boolean _tripleEquals = (_producingFunction == null);
              if (_tripleEquals) {
                String _fieldName = ModelUtil.fieldName(field);
                String _plus = ("text input for " + _fieldName);
                String _plus_1 = (_plus + ", which has no server-side embedding or bm25 function");
                throw Unsupported.of(_plus_1);
              }
              _xblockexpression_1 = MilvusStatements.vector("text", Literals.of(input.getValue()));
            }
            _switchResult = _xblockexpression_1;
            break;
          case ID:
            Code.Make _xblockexpression_2 = null;
            {
              VectorCollection _elvis = null;
              VectorCollection _lookupCollection = input.getLookupCollection();
              if (_lookupCollection != null) {
                _elvis = _lookupCollection;
              } else {
                _elvis = collection;
              }
              final VectorCollection source = _elvis;
              Code.Call _runtime = Code.runtime("lookup_vector", MilvusSchema.kw("collection_name", Code.text(source.getName()), 
                "field", Code.text(ModelUtil.fieldName(field)), "id", MilvusNumbers.of(input.getValue())));
              Code.Let _let = new Code.Let(variable, _runtime);
              prelude.add(_let);
              String _denseKind = MilvusStatements.denseKind(field);
              Code.Ref _ref = new Code.Ref(variable);
              _xblockexpression_2 = MilvusStatements.vector(_denseKind, _ref);
            }
            _switchResult = _xblockexpression_2;
            break;
          default:
            String _literal = input.getKind().getLiteral();
            String _plus = (_literal + " query input");
            throw Unsupported.of(_plus);
        }
      } else {
        String _literal = input.getKind().getLiteral();
        String _plus = (_literal + " query input");
        throw Unsupported.of(_plus);
      }
      _xblockexpression = _switchResult;
    }
    return _xblockexpression;
  }

  /**
   * Score bounds (MAPPING.md note 20). The bound that cuts the end of the ranking goes to the server as radius, which leaves out the
   * hits that equal it, so it is one binary32 step wider. The bound that cuts the start is applied by the runtime: the server
   * would apply it before limit and offset, and other records would move up.
   */
  private void bounds(final ScoreBounds bounds, final String metric, final boolean nativeScore, final Map<String, Code.Expr> knobs, final Code.Entries hits) {
    if ((bounds == null)) {
      return;
    }
    final boolean hasMin = ModelUtil.written(bounds, "min");
    final boolean hasMax = ModelUtil.written(bounds, "max");
    boolean _contains = Collections.<String>unmodifiableList(CollectionLiterals.<String>newArrayList("COSINE", "IP", "BM25")).contains(metric);
    if (_contains) {
      if (hasMin) {
        double _min = bounds.getMin();
        knobs.put("radius", Code.num(Math.nextDown(((float) _min))));
      }
      if (hasMax) {
        hits.put("max_score", Code.num(bounds.getMax()));
      }
    } else {
      if (nativeScore) {
        if (hasMax) {
          double _max = bounds.getMax();
          knobs.put("radius", Code.num(Math.nextUp(((float) _max))));
        }
        if (hasMin) {
          hits.put("min_score", Code.num(bounds.getMin()));
        }
      } else {
        if (hasMin) {
          double _distance = this.distance(metric, bounds.getMin());
          knobs.put("radius", Code.num(Math.nextUp(((float) _distance))));
        }
        if (hasMax) {
          hits.put("max_score", Code.num(bounds.getMax()));
        }
      }
    }
  }

  private double distance(final String metric, final double similarity) {
    double _switchResult = (double) 0;
    if (metric != null) {
      switch (metric) {
        case "L2":
          double _xblockexpression = (double) 0;
          {
            if ((similarity > 0)) {
              throw Unsupported.of("a positive similarity bound on euclidean distance");
            }
            _xblockexpression = (similarity * similarity);
          }
          _switchResult = _xblockexpression;
          break;
        case "HAMMING":
          _switchResult = (-similarity);
          break;
        case "JACCARD":
          _switchResult = (1 - similarity);
          break;
        default:
          _switchResult = similarity;
          break;
      }
    } else {
      _switchResult = similarity;
    }
    return _switchResult;
  }

  private void tuning(final SearchParams params, final String indexType, final Map<String, Code.Expr> knobs, final Code.Entries args) {
    if ((params == null)) {
      return;
    }
    boolean _written = ModelUtil.written(params, "targetRecall");
    if (_written) {
      throw Unsupported.of("target-recall: Milvus exposes no query-time recall target");
    }
    boolean _written_1 = ModelUtil.written(params, "candidatePool");
    if (_written_1) {
      String _xifexpression = null;
      boolean _startsWith = indexType.startsWith("HNSW");
      if (_startsWith) {
        _xifexpression = "ef";
      } else {
        String _xifexpression_1 = null;
        boolean _equals = Objects.equals(indexType, "DISKANN");
        if (_equals) {
          _xifexpression_1 = "search_list";
        } else {
          String _xifexpression_2 = null;
          boolean _equals_1 = Objects.equals(indexType, "GPU_CAGRA");
          if (_equals_1) {
            _xifexpression_2 = "itopk_size";
          } else {
            _xifexpression_2 = null;
          }
          _xifexpression_1 = _xifexpression_2;
        }
        _xifexpression = _xifexpression_1;
      }
      final String key = _xifexpression;
      if ((key == null)) {
        Concealments.text(this.notes, params, "candidatePool", (("candidates for index type " + indexType) + ", which has no candidate pool (Milvus has ef for HNSW, search_list for DISKANN, itopk_size for GPU_CAGRA)"));
      } else {
        knobs.put(key, Code.num(params.getCandidatePool()));
      }
    }
    boolean _written_2 = ModelUtil.written(params, "probes");
    if (_written_2) {
      boolean _contains = indexType.contains("IVF");
      if (_contains) {
        knobs.put("nprobe", Code.num(params.getProbes()));
      } else {
        Concealments.text(this.notes, params, "probes", (("probes for index type " + indexType) + ", which has no lists to probe (nprobe belongs to IVF indexes)"));
      }
    }
    boolean _written_3 = ModelUtil.written(params, "timeoutMillis");
    if (_written_3) {
      int _timeoutMillis = params.getTimeoutMillis();
      double _divide = (_timeoutMillis / 1000.0);
      args.put("timeout", Code.num(_divide));
    }
    if ((params.isExhaustive() && (!Objects.equals(indexType, "FLAT")))) {
      throw Unsupported.of((("exhaustive on a Milvus " + indexType) + " index; a Milvus search is exact only on a FLAT index. Declare the vector index family flat, or omit exhaustive"));
    }
    Concealments.note(this.notes, params, "a Milvus search takes no bound on visited vectors, no quantization refinement and no filter strategy per query", "scanBudget", "oversampling", "rescore", "filterStrategy");
    knobs.putAll(this.schema.extValues(params));
  }

  private Code.Make ranker(final BoostBlock boost) {
    Code.Make _xblockexpression = null;
    {
      int _size = boost.getFunctions().size();
      boolean _notEquals = (_size != 1);
      if (_notEquals) {
        throw Unsupported.of("boosting with several functions; a Milvus function score takes a single function");
      }
      if ((ModelUtil.written(boost, "combine") || ModelUtil.written(boost, "apply"))) {
        throw Unsupported.of(("boost combine and apply modes" + MilvusStatements.PENDING));
      }
      final BoostFunction function = IterableExtensions.<BoostFunction>head(boost.getFunctions());
      if (((!Objects.equals(function.getKind(), EBoostKind.DECAY)) || (function.getTarget() == null))) {
        String _literal = function.getKind().getLiteral();
        String _plus = (_literal + " boost functions");
        String _plus_1 = (_plus + MilvusStatements.PENDING);
        throw Unsupported.of(_plus_1);
      }
      if ((ModelUtil.written(function, "weight") || (function.getCondition() != null))) {
        throw Unsupported.of(("weighted or conditional decay boosts" + MilvusStatements.PENDING));
      }
      String _elvis = null;
      String _name = function.getName();
      if (_name != null) {
        _elvis = _name;
      } else {
        _elvis = "decay";
      }
      final Code.Entries args = MilvusSchema.kw(
        "strategy", Code.text("decay"), 
        "name", Code.text(_elvis), 
        "field", Code.text(MilvusFilter.path(function.getTarget())), 
        "function", Code.text(function.getShape().getLiteral()), 
        "origin", this.timeValue(function.getOrigin()), 
        "scale", this.timeValue(function.getScale()));
      Literal _decayOffset = function.getDecayOffset();
      boolean _tripleNotEquals = (_decayOffset != null);
      if (_tripleNotEquals) {
        args.put("offset", this.timeValue(function.getDecayOffset()));
      }
      boolean _written = ModelUtil.written(function, "decayRate");
      if (_written) {
        args.put("decay", Code.num(function.getDecayRate()));
      }
      _xblockexpression = Code.make("Ranker", args);
    }
    return _xblockexpression;
  }

  private Code.Expr timeValue(final Literal literal) {
    Code.Expr _xifexpression = null;
    if ((literal instanceof NumberLit)) {
      _xifexpression = Literals.of(literal);
    } else {
      _xifexpression = Code.runtime("time_value", MilvusSchema.kw("value", Literals.of(literal)));
    }
    return _xifexpression;
  }

  private Code.Expr outputFields(final VectorCollection collection, final EObject query) {
    return this.outputFields(collection, query, false);
  }

  /**
   * Searches also request the primary key, which some SDKs omit from hits unless it is an output field.
   */
  private Code.Expr outputFields(final VectorCollection collection, final EObject query, final boolean withKey) {
    Code.Items _xblockexpression = null;
    {
      Object _feature = this.feature(query, "output");
      final OutputSpec output = ((OutputSpec) _feature);
      Object _elvis = null;
      Object _feature_1 = this.feature(query, "excluded");
      if (_feature_1 != null) {
        _elvis = _feature_1;
      } else {
        ArrayList<Object> _newArrayList = CollectionLiterals.<Object>newArrayList();
        _elvis = _newArrayList;
      }
      final List<Field> excluded = ((List<Field>) _elvis);
      Object _feature_2 = this.feature(query, "withVectors");
      final boolean withVectors = Objects.equals(Boolean.TRUE, _feature_2);
      final List<String> names = CollectionLiterals.<String>newArrayList();
      if (withKey) {
        String _primaryKey = this.primaryKey(collection);
        names.add(_primaryKey);
      }
      if (((output == null) || output.isAllFields())) {
        final Function1<PayloadField, Boolean> _function = (PayloadField it) -> {
          boolean _contains = excluded.contains(it);
          return Boolean.valueOf((!_contains));
        };
        final Function1<PayloadField, String> _function_1 = (PayloadField it) -> {
          return it.getName();
        };
        Iterable<String> _map = IterableExtensions.<PayloadField, String>map(IterableExtensions.<PayloadField>filter(Iterables.<PayloadField>filter(collection.getFields(), PayloadField.class), _function), _function_1);
        Iterables.<String>addAll(names, _map);
      } else {
        final Function1<Field, Boolean> _function_2 = (Field it) -> {
          boolean _contains = excluded.contains(it);
          return Boolean.valueOf((!_contains));
        };
        final Function1<Field, String> _function_3 = (Field it) -> {
          return ModelUtil.fieldName(it);
        };
        Iterable<String> _map_1 = IterableExtensions.<Field, String>map(IterableExtensions.<Field>filter(output.getFields(), _function_2), _function_3);
        Iterables.<String>addAll(names, _map_1);
      }
      if (withVectors) {
        final Function1<VectorField, Boolean> _function_4 = (VectorField it) -> {
          boolean _xblockexpression_1 = false;
          {
            final Function function = ModelUtil.producingFunction(collection, it);
            _xblockexpression_1 = ((!excluded.contains(it)) && ((function == null) || (!Objects.equals(function.getType(), EFunctionType.BM25))));
          }
          return Boolean.valueOf(_xblockexpression_1);
        };
        final Function1<VectorField, String> _function_5 = (VectorField it) -> {
          return ModelUtil.fieldName(it);
        };
        Iterable<String> _map_2 = IterableExtensions.<VectorField, String>map(IterableExtensions.<VectorField>filter(ModelUtil.vectorFields(collection), _function_4), _function_5);
        Iterables.<String>addAll(names, _map_2);
      }
      _xblockexpression = Code.texts(names.stream().distinct().toList());
    }
    return _xblockexpression;
  }

  private MilvusFilter scopedFilter(final VectorCollection collection, final FilterBlock block, final String namespace, final Tenant tenant) {
    MilvusFilter _xblockexpression = null;
    {
      final MilvusFilter where = new MilvusFilter().where(block);
      final Field key = ModelUtil.partitionKey(collection);
      String _elvis = null;
      String _name = null;
      if (tenant!=null) {
        _name=tenant.getName();
      }
      if (_name != null) {
        _elvis = _name;
      } else {
        _elvis = namespace;
      }
      final String slice = _elvis;
      if (((slice != null) && (key != null))) {
        String _fieldName = ModelUtil.fieldName(key);
        String _plus = (_fieldName + " == ");
        String _str = Py.str(slice);
        String _plus_1 = (_plus + _str);
        where.add(_plus_1);
      }
      _xblockexpression = where;
    }
    return _xblockexpression;
  }

  private void partitionNames(final Code.Entries args, final VectorCollection collection, final EObject query) {
    Object _elvis = null;
    Object _feature = this.feature(query, "partitions");
    if (_feature != null) {
      _elvis = _feature;
    } else {
      ArrayList<Object> _newArrayList = CollectionLiterals.<Object>newArrayList();
      _elvis = _newArrayList;
    }
    final List<Partition> partitions = ((List<Partition>) _elvis);
    final List<String> names = CollectionLiterals.<String>newArrayList();
    final Function1<Partition, String> _function = (Partition it) -> {
      return it.getName();
    };
    List<String> _map = ListExtensions.<Partition, String>map(partitions, _function);
    Iterables.<String>addAll(names, _map);
    Object _feature_1 = this.feature(query, "tenant");
    final Tenant tenant = ((Tenant) _feature_1);
    String _elvis_1 = null;
    String _name = null;
    if (tenant!=null) {
      _name=tenant.getName();
    }
    if (_name != null) {
      _elvis_1 = _name;
    } else {
      Object _feature_2 = this.feature(query, "namespace");
      _elvis_1 = ((String) _feature_2);
    }
    final String slice = _elvis_1;
    if (((slice != null) && (ModelUtil.partitionKey(collection) == null))) {
      names.add(slice);
    }
    boolean _isEmpty = names.isEmpty();
    boolean _not = (!_isEmpty);
    if (_not) {
      args.put("partition_names", Code.texts(names));
    }
  }

  private void partitionName(final Code.Entries args, final VectorCollection collection, final String namespace, final Tenant tenant, final Partition partition) {
    String _elvis = null;
    String _name = null;
    if (tenant!=null) {
      _name=tenant.getName();
    }
    if (_name != null) {
      _elvis = _name;
    } else {
      _elvis = namespace;
    }
    final String slice = _elvis;
    final Field key = ModelUtil.partitionKey(collection);
    if (((partition != null) && (key != null))) {
      throw Unsupported.of("explicit partitions together with a partition key");
    }
    if ((((partition != null) && (slice != null)) && (key == null))) {
      throw Unsupported.of("a partition together with a tenant or namespace");
    }
    if ((partition != null)) {
      args.put("partition_name", Code.text(partition.getName()));
    } else {
      if (((slice != null) && (key == null))) {
        args.put("partition_name", Code.text(slice));
      }
    }
  }

  private void writeScope(final Code.Entries args, final VectorCollection collection, final String namespace, final Tenant tenant, final Partition partition) {
    final Field key = ModelUtil.partitionKey(collection);
    String _elvis = null;
    String _name = null;
    if (tenant!=null) {
      _name=tenant.getName();
    }
    if (_name != null) {
      _elvis = _name;
    } else {
      _elvis = namespace;
    }
    final String slice = _elvis;
    if (((slice != null) && (key != null))) {
      String _fieldName = ModelUtil.fieldName(key);
      Code.Text _text = Code.text(slice);
      Pair<String, Code.Text> _mappedTo = Pair.<String, Code.Text>of(_fieldName, _text);
      args.put("defaults", Code.entries(Collections.<String, Code.Text>unmodifiableMap(CollectionLiterals.<String, Code.Text>newHashMap(_mappedTo))));
      this.partitionName(args, collection, null, null, partition);
    } else {
      this.partitionName(args, collection, namespace, tenant, partition);
    }
  }

  private void consistency(final Code.Entries args, final EObject query) {
    boolean _written = ModelUtil.written(query, "consistency");
    if (_written) {
      Object _feature = this.feature(query, "consistency");
      args.put("consistency_level", this.schema.consistency(((EConsistencyLevel) _feature)));
    }
  }

  private void extensions(final Code.Entries args, final EObject host) {
    final Map<String, Code.Expr> values = this.schema.extValues(host);
    boolean _isEmpty = values.isEmpty();
    boolean _not = (!_isEmpty);
    if (_not) {
      args.put("extensions", Code.entries(values));
    }
  }

  private Code.Expr rows(final RecordSource source) {
    Code.Expr _switchResult = null;
    boolean _matched = false;
    if (source instanceof FileSource) {
      _matched=true;
      _switchResult = Code.runtime("read_records", MilvusSchema.kw("location", Code.text(((FileSource)source).getLocation())));
    }
    if (!_matched) {
      if (source instanceof InlineRecords) {
        _matched=true;
        final Function1<RecordLiteral, Code.Expr> _function = (RecordLiteral it) -> {
          return this.record(it);
        };
        _switchResult = Code.items(ListExtensions.<RecordLiteral, Code.Expr>map(((InlineRecords)source).getRecords(), _function));
      }
    }
    if (!_matched) {
      if (source instanceof ParamSource) {
        _matched=true;
        _switchResult = Literals.of(((ParamSource)source).getParam());
      }
    }
    return _switchResult;
  }

  private Code.Expr record(final RecordLiteral record) {
    Code.Entries _xblockexpression = null;
    {
      final Code.Entries result = Code.entries();
      EList<RecordEntry> _entries = record.getEntries();
      for (final RecordEntry entry : _entries) {
        result.put(ModelUtil.fieldName(entry.getField()), MilvusNumbers.of(entry.getValue()));
      }
      _xblockexpression = result;
    }
    return _xblockexpression;
  }

  private String primaryKey(final VectorCollection collection) {
    return ModelUtil.fieldName(collection.getPrimaryKey());
  }

  /**
   * The key name that integers() leaves out: the primary key, whose values the drivers adapt; on a collection derived from
   * an external source none (the empty name), as its key is a source-backed field that Milvus does not key by.
   */
  private String sourceKeyName(final VectorCollection collection) {
    String _xifexpression = null;
    ExternalSource _external = collection.getExternal();
    boolean _tripleEquals = (_external == null);
    if (_tripleEquals) {
      _xifexpression = this.primaryKey(collection);
    } else {
      _xifexpression = "";
    }
    return _xifexpression;
  }

  private VectorField vectorFieldOf(final VectorIndex index) {
    VectorField _elvis = null;
    VectorField _field = index.getField();
    if (_field != null) {
      _elvis = _field;
    } else {
      VectorField _containerOfType = EcoreUtil2.<VectorField>getContainerOfType(index, VectorField.class);
      _elvis = _containerOfType;
    }
    return _elvis;
  }

  private VectorCollection indexCollection(final Index index) {
    VectorCollection _xblockexpression = null;
    {
      final VectorCollection owner = ModelUtil.owningCollection(index);
      if ((owner != null)) {
        return owner;
      }
      Field _switchResult = null;
      boolean _matched = false;
      if (index instanceof VectorIndex) {
        _matched=true;
        _switchResult = ((VectorIndex)index).getField();
      }
      if (!_matched) {
        if (index instanceof PayloadIndex) {
          _matched=true;
          _switchResult = ((PayloadIndex)index).getTarget().getField();
        }
      }
      final Field field = _switchResult;
      VectorCollection _xifexpression = null;
      if ((field == null)) {
        _xifexpression = null;
      } else {
        _xifexpression = ModelUtil.owningCollection(field);
      }
      final VectorCollection collection = _xifexpression;
      if ((collection == null)) {
        throw Unsupported.of("an index whose field belongs to no collection");
      }
      _xblockexpression = collection;
    }
    return _xblockexpression;
  }

  private String defaultDatabase() {
    String _elvis = null;
    final Function1<Connection, String> _function = (Connection it) -> {
      return it.getDatabaseName();
    };
    String _head = IterableExtensions.<String>head(IterableExtensions.<String>filterNull(ListExtensions.<Connection, String>map(EcoreUtil2.<Connection>getAllContentsOfType(this.script, Connection.class), _function)));
    if (_head != null) {
      _elvis = _head;
    } else {
      _elvis = "default";
    }
    return _elvis;
  }

  @XbaseGenerated
  public List<Code.Stmt> body(final Method it) {
    if (it instanceof Alter) {
      return _body((Alter)it);
    } else if (it instanceof AwaitIndex) {
      return _body((AwaitIndex)it);
    } else if (it instanceof BatchQuery) {
      return _body((BatchQuery)it);
    } else if (it instanceof BulkImport) {
      return _body((BulkImport)it);
    } else if (it instanceof Clone) {
      return _body((Clone)it);
    } else if (it instanceof Compact) {
      return _body((Compact)it);
    } else if (it instanceof Count) {
      return _body((Count)it);
    } else if (it instanceof Create) {
      return _body((Create)it);
    } else if (it instanceof Delete) {
      return _body((Delete)it);
    } else if (it instanceof Describe) {
      return _body((Describe)it);
    } else if (it instanceof DistanceMatrix) {
      return _body((DistanceMatrix)it);
    } else if (it instanceof Drop) {
      return _body((Drop)it);
    } else if (it instanceof DropSnapshot) {
      return _body((DropSnapshot)it);
    } else if (it instanceof EmbeddingMigration) {
      return _body((EmbeddingMigration)it);
    } else if (it instanceof Flush) {
      return _body((Flush)it);
    } else if (it instanceof GenerativeSearch) {
      return _body((GenerativeSearch)it);
    } else if (it instanceof GetById) {
      return _body((GetById)it);
    } else if (it instanceof HybridSearch) {
      return _body((HybridSearch)it);
    } else if (it instanceof Insert) {
      return _body((Insert)it);
    } else if (it instanceof KeywordSearch) {
      return _body((KeywordSearch)it);
    } else if (it instanceof ListObjects) {
      return _body((ListObjects)it);
    } else if (it instanceof Load) {
      return _body((Load)it);
    } else if (it instanceof RebuildIndex) {
      return _body((RebuildIndex)it);
    } else if (it instanceof RecommendSearch) {
      return _body((RecommendSearch)it);
    } else if (it instanceof RefreshExternal) {
      return _body((RefreshExternal)it);
    } else if (it instanceof Release) {
      return _body((Release)it);
    } else if (it instanceof Restore) {
      return _body((Restore)it);
    } else if (it instanceof Sample) {
      return _body((Sample)it);
    } else if (it instanceof Scroll) {
      return _body((Scroll)it);
    } else if (it instanceof Snapshot) {
      return _body((Snapshot)it);
    } else if (it instanceof SwapAlias) {
      return _body((SwapAlias)it);
    } else if (it instanceof Truncate) {
      return _body((Truncate)it);
    } else if (it instanceof Update) {
      return _body((Update)it);
    } else if (it instanceof Upsert) {
      return _body((Upsert)it);
    } else if (it instanceof VectorSearch) {
      return _body((VectorSearch)it);
    } else if (it instanceof Transaction) {
      return _body((Transaction)it);
    } else if (it != null) {
      return _body(it);
    } else {
      throw new IllegalArgumentException("Unhandled parameter types: " +
        Arrays.<Object>asList(it).toString());
    }
  }
}
