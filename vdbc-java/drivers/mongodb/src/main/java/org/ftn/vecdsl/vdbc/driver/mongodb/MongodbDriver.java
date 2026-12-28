/*
 * vecdsl-driver-mongodb for Java (io.github.evolvec.vecdsl:vecdsl-driver-mongodb 0.1.0). Apache-2.0.
 */
package org.ftn.vecdsl.vdbc.driver.mongodb;

import java.lang.invoke.MethodHandle;
import java.util.List;
import java.util.Locale;
import java.util.Map;
import java.util.Set;
import java.util.TreeSet;
import java.util.concurrent.CompletableFuture;
import java.util.concurrent.ConcurrentHashMap;
import java.util.concurrent.TimeUnit;
import java.util.function.Function;
import java.util.regex.Pattern;

import org.bson.Document;

import com.mongodb.ConnectionString;
import com.mongodb.MongoBulkWriteException;
import com.mongodb.MongoClientSettings;
import com.mongodb.MongoCommandException;
import com.mongodb.MongoCredential;
import com.mongodb.MongoException;
import com.mongodb.MongoExecutionTimeoutException;
import com.mongodb.MongoOperationTimeoutException;
import com.mongodb.MongoSecurityException;
import com.mongodb.MongoSocketException;
import com.mongodb.MongoSocketReadTimeoutException;
import com.mongodb.MongoSocketWriteTimeoutException;
import com.mongodb.MongoTimeoutException;
import com.mongodb.MongoWriteConcernException;
import com.mongodb.MongoWriteException;
import com.mongodb.client.MongoClient;
import com.mongodb.client.MongoClients;

import org.ftn.vecdsl.vdbc.Capabilities;
import org.ftn.vecdsl.vdbc.Driver;
import org.ftn.vecdsl.vdbc.driver.mongodb.runtime.MongodbRuntime;
import org.ftn.vecdsl.vdbc.spi.Descriptor;
import org.ftn.vecdsl.vdbc.spi.ExecutionContext;
import org.ftn.vecdsl.vdbc.spi.RawResult;
import org.ftn.vecdsl.vdbc.spi.RuntimeRefusal;
import org.ftn.vecdsl.vdbc.spi.Session;
import org.ftn.vecdsl.vdbc.spi.Spi;
import org.ftn.vecdsl.vdbc.spi.StatementPlan;
import org.ftn.vecdsl.vdbc.spi.VendorDriver;
import org.ftn.vecdsl.vdbc.spi.VendorFailure;

/**
 * The VDBC 0.1 vendor driver for MongoDB with MongoDB Search and Vector Search in Java, through
 * org.mongodb:mongodb-driver-sync (the synchronous MongoDB Java driver).
 *
 * <p>
 * The driver implements the SPI of SPEC 9.1. It runs the generated statement methods the core hands it in each plan
 * and holds no mapping from vecDSL to MongoDB commands (the generator builds every command document, index definition
 * and pipeline). It ships the generated Java runtime library and the shared result-shape module it calls byte for byte,
 * in the package {@code org.ftn.vecdsl.vdbc.driver.mongodb.runtime} instead of the program's, and both sources as the
 * resources {@code META-INF/vecdsl/runtime/MongodbRuntime.java} and {@code .../Shapes.java} (SPEC 9.1, D22; the
 * core's identity check compares the files that end in Runtime.java).
 *
 * <p>
 * The target is one mongod with mongot as a single-node replica set, as the image
 * {@code mongodb/mongodb-atlas-local:9.0.4} of the generated compose file runs them; an Atlas cluster
 * ({@code mongodb+srv://}) is not a target.
 *
 * <p>
 * Where the driver adds code, and why (everything else is the generated code and its runtime):
 * <ul>
 * <li>URL {@code vecdsl:mongodb:mongodb://<host>:<port>/[?<options>]} and the options {@code user},
 * {@code passwordEnv}, {@code timeoutSeconds}, as the Python driver. The generated program reads VECDSL_MONGODB_URI, the
 * user from VECDSL_MONGODB_USER and the password from VECDSL_MONGODB_PASSWORD; a VDBC connection takes the server from
 * the URL and the credential from the variables the options name, through the connection's resolver.</li>
 * <li>Refusals of the URL: user information, {@code mongodb+srv://}, a database in the path (the path of a MongoDB URI
 * is its authentication database, which the generated runtime fixes to admin; a user of another database connects
 * through {@code wrap}).</li>
 * <li>The runtime's {@code Client} built without its constructor (which reads the user and the password with
 * System.getenv): the driver builds the MongoClient with the runtime's own settings (the connection string, the
 * application name vecdsl, the server selection, connect and read timeouts of {@code timeoutSeconds}, the credential
 * with authentication database admin) and adopts a runtime Client over it for each generated module; one
 * {@code ping} at {@code connect} makes an unreachable server or a wrong password a connect error (VN000).</li>
 * <li>{@code wrap}: the application's {@code com.mongodb.client.MongoClient}; nothing is changed on it.</li>
 * <li>Hits: the key field, {@code score}, {@code highlights} (or the shared module's {@code highlight}) and
 * {@code explanation} taken out of each record (SPEC 9.3).</li>
 * <li>{@code translate}: the MongoException behind the runtime's MongodbFailure, by the server's error code and code
 * name (vendor code {@code <code> <codeName>}); the runtime's bounded waits (an index build, a write mongot does not
 * show yet, a new search index definition) are VT000 with the vendor code {@code vecdsl.visibility} (D26).</li>
 * </ul>
 * Not offered: cancellation and a vendor-enforced statement timeout (features().cancel false, timeout CORE, as the
 * Python driver). The generated runtime runs commands and aggregations without an operation id the driver could pass
 * to killOp, and the core's timeout leaves the call running to its end, so a program's {@code transaction} always ends
 * in the runtime's own commit or abort (its ClientSession is closed in a try-with-resources, which aborts an open
 * transaction): the rollback after a stopped call does not arise. The driver does not rely on maxTimeMS or killOp to
 * stop the work on the server. Transactions are the program's {@code transaction}
 * statement, not a VDBC transaction (D6). Not offered either: the connection's environment resolver for {@code env("V")}
 * in program text.
 */
public final class MongodbDriver implements VendorDriver {

	public static final String VERSION = "0.1.0";
	public static final String VENDOR = "mongodb";
	public static final String ARTIFACT = "org.mongodb:mongodb-driver-sync";
	/** The version the generated pom.xml pins (mongodb.properties sdk.java.version), as a Maven range. */
	public static final String SUPPORTED = "[5.14.0]";
	public static final String DEFAULT_USER_ENV = "VECDSL_MONGODB_USER";
	public static final String DEFAULT_PASSWORD_ENV = "VECDSL_MONGODB_PASSWORD";
	public static final double DEFAULT_TIMEOUT_SECONDS = 30;
	public static final String AUTH_SOURCE = "admin";
	public static final String VISIBILITY = "vecdsl.visibility";
	static final String PREFIX = "vecdsl:mongodb:";
	static final List<String> OPTIONS = List.of("user", "passwordEnv", "timeoutSeconds");
	/** DuplicateKey (and its legacy forms), NamespaceExists, IndexAlreadyExists, IndexOptionsConflict, ..., WriteConflict. */
	static final Set<Integer> EXISTS = Set.of(11000, 11001, 12582, 48, 68, 85, 86, 112);
	/** NamespaceNotFound, IndexNotFound, UserNotFound, RoleNotFound. */
	static final Set<Integer> MISSING = Set.of(26, 27, 11, 31);
	/** Unauthorized, AuthenticationFailed, AtlasError (authentication). */
	static final Set<Integer> AUTH = Set.of(13, 18, 8000);
	static final Set<Integer> TRANSIENT = Set.of(6, 7, 89, 91, 189, 262, 9001, 10107, 11600, 11602, 13435, 13436, 64);
	/** MaxTimeMSExpired, NetworkTimeout, ExceededTimeLimit. */
	static final Set<Integer> TIMEOUT = Set.of(50, 89, 262);
	/** The runtime's bounded waits: "... was not queryable within", "did not list its new definition within", ... */
	private static final Pattern WAIT = Pattern.compile("\\bwithin \\d+(\\.\\d+)? seconds");

	@Override
	public Descriptor descriptor() {
		return new Descriptor(VENDOR, VERSION, "0.1", ">=1.0,<2.0", sdk(), Driver.Conformance.EXECUTE, null);
	}

	/**
	 * The installed mongodb-driver-sync: the core's lookup (pom.properties, manifest title) finds nothing in the Gradle-built
	 * jar (no pom.properties, Bundle-SymbolicName org.mongodb.driver-sync), so the version is the jar's manifest
	 * (Bundle-Version) or file name, else the driver's own constant {@code MongoDriverVersion.VERSION}.
	 */
	static Driver.SdkInfo sdk() {
		Driver.SdkInfo declared = Spi.sdkInfo(ARTIFACT, SUPPORTED);
		if (declared.installed() != null) {
			return declared;
		}
		String version = Versions.installed("com.mongodb.client.MongoClients", MongodbDriver.class);
		if (version == null) {
			try {
				Class<?> build = Class.forName("com.mongodb.internal.build.MongoDriverVersion", false,
						MongodbDriver.class.getClassLoader());
				Object value = build.getField("VERSION").get(null);
				version = value == null ? null : String.valueOf(value);
			} catch (ReflectiveOperationException | RuntimeException | LinkageError e) {
				version = null;
			}
		}
		return new Driver.SdkInfo(ARTIFACT, version, SUPPORTED);
	}

	/**
	 * windowedTotals true: a vector search's with-total and aggregate run in $facet after $vectorSearch, whose limit is the
	 * window, and the shared result-shape module counts its candidate window (MAPPING.md note 20).
	 */
	@Override
	public Capabilities.DriverFeatures features() {
		return Spi.driverFeatures(false, Capabilities.TimeoutEnforcement.CORE, true, List.of(), false);
	}

	@Override
	public boolean accepts(String url) {
		if (url == null || !url.startsWith(PREFIX)) {
			return false;
		}
		String part = url.substring(PREFIX.length());
		return (part.startsWith("mongodb://") || part.startsWith("mongodb+srv://")) && part.split("//", 2)[1].length() > 0;
	}

	/** The MongoDB URI of a VDBC URL; refuses what the driver does not connect to. */
	static String endpoint(String part) {
		if (part.startsWith("mongodb+srv://")) {
			throw Spi.driverError("VN000", "mongodb+srv:// names an Atlas cluster, which is not a target of the generated "
					+ "programs; connect to the Atlas Local deployment with mongodb://<host>:<port>", null);
		}
		if (!part.startsWith("mongodb://")) {
			throw Spi.driverError("VN000", "not a MongoDB URL: " + part + " (vecdsl:mongodb:mongodb://<host>:27017/)", null);
		}
		String rest = part.substring("mongodb://".length());
		String authority = rest.split("/", 2)[0].split("\\?", 2)[0];
		if (authority.contains("@")) {
			throw Spi.driverError("VN000", "the server URL must not contain user information; name the user in the option "
					+ "user and the password's variable in passwordEnv", null);
		}
		if (authority.isEmpty()) {
			throw Spi.driverError("VN000", "not a MongoDB URL: " + part + " (no host)", null);
		}
		for (String host : authority.split(",")) {
			int colon = host.lastIndexOf(':');
			if (colon >= 0 && !host.endsWith("]")) {
				String port = host.substring(colon + 1);
				if (port.isEmpty() || !port.chars().allMatch(Character::isDigit)) {
					throw Spi.driverError("VN000", "not a MongoDB URL: " + part + " (the port " + port + " is not a number)",
							null);
				}
			}
		}
		String path = rest.substring(authority.length()).split("\\?", 2)[0];
		if (!path.isEmpty() && !path.equals("/")) {
			throw Spi.driverError("VN000", "the URL names the database " + path.substring(1) + ": the path of a MongoDB URI "
					+ "is its authentication database, which the generated programs fix to admin, and a vecDSL logical "
					+ "database is a MongoDB database the program names; a user of another database connects through wrap",
					null);
		}
		try {
			new ConnectionString(part);
		} catch (IllegalArgumentException e) {
			throw Spi.driverError("VN000", "not a MongoDB URL: " + part + " (" + e.getMessage() + ")", e);
		}
		return part;
	}

	/** VN003 when mongodb-driver-sync is missing or outside the pinned range (SPEC 5, item 3). */
	static void checkSdk() {
		Driver.SdkInfo sdk = sdk();
		if (sdk.installed() == null) {
			throw Spi.driverError("VN003", "the MongoDB Java driver (" + ARTIFACT + ") is not installed (the driver supports "
					+ SUPPORTED + ")", null);
		}
		if (!Versions.inRange(sdk.installed(), SUPPORTED)) {
			throw Spi.driverError("VN003", "the MongoDB Java driver " + sdk.installed() + " is not supported (the driver "
					+ "supports " + ARTIFACT + " " + SUPPORTED + ")", null);
		}
	}

	@Override
	public Session open(String url, Map<String, Object> options, Function<String, String> env) {
		if (!accepts(url)) {
			throw Spi.driverError("VN000", "not a MongoDB URL: " + url + " (vecdsl:mongodb:mongodb://<host>:27017/)", null);
		}
		Map<String, Object> given = options == null ? Map.of() : options;
		Set<String> unknown = new TreeSet<>(given.keySet());
		unknown.removeAll(OPTIONS);
		if (!unknown.isEmpty()) {
			throw Spi.driverError("VN000", "unknown MongoDB connection options " + unknown + "; known: " + OPTIONS, null);
		}
		String part = endpoint(url.substring(PREFIX.length()));
		double seconds = DEFAULT_TIMEOUT_SECONDS;
		Object timeout = given.get("timeoutSeconds");
		if (timeout != null) {
			try {
				seconds = timeout instanceof Number n ? n.doubleValue() : Double.parseDouble(String.valueOf(timeout));
			} catch (NumberFormatException e) {
				throw Spi.driverError("VN000", "timeoutSeconds is not a number: " + timeout, e);
			}
			if (!(seconds > 0)) {
				throw Spi.driverError("VN000", "timeoutSeconds must be positive, got " + timeout, null);
			}
		}
		checkSdk();
		long millis = Math.round(seconds * 1000);
		// The runtime's own settings (MongodbRuntime.Client's constructor), with the credential from the resolver: the
		// user from the option, else the variable the generated programs read; unset: no authentication. A user
		// without a password is refused, as the runtime refuses it.
		MongoClientSettings.Builder settings = MongoClientSettings.builder().applyConnectionString(new ConnectionString(part))
				.applicationName("vecdsl")
				.applyToClusterSettings(cluster -> cluster.serverSelectionTimeout(millis, TimeUnit.MILLISECONDS))
				.applyToSocketSettings(socket -> socket.connectTimeout((int) millis, TimeUnit.MILLISECONDS)
						.readTimeout((int) millis, TimeUnit.MILLISECONDS));
		Object option = given.get("user");
		String user = option != null && !String.valueOf(option).isEmpty() ? String.valueOf(option) : env.apply(DEFAULT_USER_ENV);
		if (user != null && !user.isEmpty()) {
			Object named = given.get("passwordEnv");
			String variable = named == null || String.valueOf(named).isEmpty() ? DEFAULT_PASSWORD_ENV : String.valueOf(named);
			String password = env.apply(variable);
			if (password == null) {
				throw Spi.driverError("VN000", "the environment variable " + variable + " is not set (the password of the "
						+ "MongoDB user)", null);
			}
			settings.credential(MongoCredential.createCredential(user, AUTH_SOURCE, password.toCharArray()));
		}
		MongoClient client;
		try {
			client = MongoClients.create(settings.build());
		} catch (RuntimeException e) {
			throw Spi.driverError("VN000", "cannot build a MongoDB client for " + part + ": " + e.getMessage(), e);
		}
		try {
			client.getDatabase(AUTH_SOURCE).runCommand(new Document("ping", 1));
		} catch (RuntimeException error) {
			client.close();
			VendorFailure failure = translate(error);
			throw Spi.driverError("VT000".equals(failure.code()) ? "VT000" : "VN000", "cannot connect to MongoDB: "
					+ failure.vendorCode() + ": " + failure.vendorMessage(), error);
		}
		return new MongoSession(true, client, part, seconds);
	}

	@Override
	public Session wrap(Object client, Map<String, Object> options) {
		if (!(client instanceof MongoClient mongo)) {
			throw Spi.driverError("VN004", "a MongoDB connection wraps a com.mongodb.client.MongoClient, not "
					+ (client == null ? "null" : client.getClass().getName()), null);
		}
		if (options != null && !options.isEmpty()) {
			throw Spi.driverError("VN000", "a wrapped MongoDB connection takes no options, got " + new TreeSet<>(options
					.keySet()), null);
		}
		checkSdk();
		return new MongoSession(false, mongo, "the application's MongoClient", DEFAULT_TIMEOUT_SECONDS);
	}

	@Override
	public RawResult execute(Session session, StatementPlan plan, Map<String, Object> bindings,
			ExecutionContext context) {
		MongoSession m = (MongoSession) session;
		Object raw;
		try {
			MethodHandle compiled = plan.compiled();
			raw = compiled.invoke(m.runtimeClient(), bindings);
		} catch (UnsupportedOperationException refusal) {
			if (Adopt.isRuntimeRefusal(refusal)) {
				throw new RuntimeRefusal(refusal.getMessage(), refusal);
			}
			throw refusal;
		} catch (RuntimeException | Error failure) {
			throw failure;
		} catch (Throwable other) {
			throw new IllegalStateException(other.getMessage(), other);
		}
		return Raw.adapt(plan, raw);
	}

	/** The first MongoException in the cause chain (the runtime wraps it in its MongodbFailure), or null. */
	static MongoException mongo(Throwable error) {
		int depth = 0;
		for (Throwable t = error; t != null && depth < 8; t = t.getCause(), depth++) {
			if (t instanceof MongoException m) {
				return m;
			}
			if (t.getCause() == t) {
				break;
			}
		}
		return null;
	}

	/** The server's error code of a MongoException: the command's, the first write error's, else getCode(). */
	static int codeOf(MongoException m) {
		if (m instanceof MongoWriteException w) {
			return w.getError().getCode();
		}
		if (m instanceof MongoBulkWriteException b && !b.getWriteErrors().isEmpty()) {
			return b.getWriteErrors().get(0).getCode();
		}
		if (m instanceof MongoWriteConcernException c) {
			return c.getWriteConcernError().getCode();
		}
		return m.getCode();
	}

	static String codeNameOf(MongoException m) {
		if (m instanceof MongoCommandException c) {
			String name = c.getErrorCodeName();
			return name == null || name.isEmpty() ? null : name;
		}
		if (m instanceof MongoWriteConcernException c) {
			String name = c.getWriteConcernError().getCodeName();
			return name == null || name.isEmpty() ? null : name;
		}
		return null;
	}

	@Override
	public VendorFailure translate(Throwable error) {
		String message = String.valueOf(error.getMessage());
		MongoException m = mongo(error);
		if (m != null) {
			String kind = m.getClass().getSimpleName();
			int number = codeOf(m);
			String name = codeNameOf(m);
			String code = number > 0 && name != null ? number + " " + name : number > 0 ? String.valueOf(number) : kind;
			if (m instanceof MongoExecutionTimeoutException || m instanceof MongoSocketReadTimeoutException
					|| m instanceof MongoSocketWriteTimeoutException || m instanceof MongoOperationTimeoutException
					|| TIMEOUT.contains(number) || (m instanceof MongoWriteConcernException c
							&& c.getWriteConcernError().getDetails().getBoolean("wtimeout",
									org.bson.BsonBoolean.FALSE).getValue())) {
				return new VendorFailure("VT000", true, code, message);
			}
			boolean server = m instanceof MongoCommandException || m instanceof MongoWriteException
					|| m instanceof MongoBulkWriteException || m instanceof com.mongodb.MongoServerException;
			if (!server && (m instanceof MongoSocketException || m instanceof MongoTimeoutException
					|| m instanceof com.mongodb.MongoServerUnavailableException
					|| m instanceof com.mongodb.MongoConnectionPoolClearedException)) {
				return new VendorFailure("VN000", true, code, message);
			}
			if (m instanceof MongoSecurityException || (server && AUTH.contains(number))) {
				return new VendorFailure("VN000", true, code, message);
			}
			if (EXISTS.contains(number) || m instanceof com.mongodb.DuplicateKeyException) {
				return new VendorFailure("VE002", false, code, message);
			}
			if (MISSING.contains(number)) {
				return new VendorFailure("VE003", false, code, message);
			}
			if (TRANSIENT.contains(number) || m.hasErrorLabel(MongoException.TRANSIENT_TRANSACTION_ERROR_LABEL)
					|| m.hasErrorLabel("RetryableWriteError")) {
				return new VendorFailure("VE001", true, code, message);
			}
			return new VendorFailure("VE000", false, code, message);
		}
		for (Throwable t = error; t != null; t = t.getCause()) {
			String text = String.valueOf(t.getMessage());
			if (t instanceof IllegalStateException && text.startsWith("state should be: open")) {
				return new VendorFailure("VN001", true, t.getClass().getSimpleName(), message);
			}
			if (t instanceof IllegalStateException && WAIT.matcher(text).find()) {
				// the runtime's bounded waits: awaitIndex, the probes after a write, updateSearchIndex (D26)
				return new VendorFailure("VT000", true, VISIBILITY, message);
			}
			if (t.getCause() == t) {
				break;
			}
		}
		String name = error.getClass().getSimpleName();
		String lowered = message.toLowerCase(Locale.ROOT);
		if (lowered.contains("already exist")) {
			return new VendorFailure("VE002", false, name, message);
		}
		if (lowered.contains("not found") || lowered.contains("does not exist")) {
			return new VendorFailure("VE003", false, name, message);
		}
		return new VendorFailure("VE000", false, name, message);
	}

	/** One command on the admin database within the timeout (a closed MongoClient raises IllegalStateException). */
	static Document admin(MongoSession m, String command, Integer timeoutMs) {
		CompletableFuture<Document> call = CompletableFuture.supplyAsync(() -> m.mongo.getDatabase(AUTH_SOURCE).runCommand(
				new Document(command, 1)));
		try {
			return call.get(timeoutMs != null && timeoutMs > 0 ? timeoutMs : Math.round(m.timeout * 1000) + 1000,
					TimeUnit.MILLISECONDS);
		} catch (InterruptedException e) {
			Thread.currentThread().interrupt();
			call.cancel(true);
			return null;
		} catch (java.util.concurrent.ExecutionException | java.util.concurrent.TimeoutException | RuntimeException e) {
			call.cancel(true);
			return null;
		}
	}

	/** A positive check of the client (SPEC 6.3, item 4): the server answers {@code ping}. */
	@Override
	public boolean isValid(Session session, Integer timeoutMs) {
		MongoSession m = (MongoSession) session;
		if (m.closed) {
			return false;
		}
		Document answer = admin(m, "ping", timeoutMs);
		if (answer == null) {
			return false;
		}
		Object ok = answer.get("ok");
		return ok instanceof Number n && n.doubleValue() == 1.0;
	}

	/** The server's version ({@code buildInfo}, {@code version}), for example "9.0.4". */
	@Override
	public String serverVersion(Session session) {
		Document info = admin((MongoSession) session, "buildInfo", 10_000);
		Object version = info == null ? null : info.get("version");
		return version == null ? null : String.valueOf(version);
	}

	@Override
	public void close(Session session) {
		MongoSession m = (MongoSession) session;
		if (m.closed) {
			return;
		}
		m.closed = true;
		m.clients.clear();
		if (m.owned) {
			m.mongo.close();
		}
	}

	// ------------------------------------------------------------------------------------------------ the session

	/**
	 * The vendor client is the MongoClient (what unwrap() returns); the runtime client is a function from each generated
	 * module's runtime class to that module's Client over the same MongoClient and URL.
	 */
	static final class MongoSession implements Session {
		final boolean owned;
		final MongoClient mongo;
		final String url;
		final double timeout;
		final Map<Class<?>, Object> clients = new ConcurrentHashMap<>();
		final Function<Class<?>, Object> factory;
		volatile boolean closed;

		MongoSession(boolean owned, MongoClient mongo, String url, double timeout) {
			this.owned = owned;
			this.mongo = mongo;
			this.url = url;
			this.timeout = timeout;
			this.factory = runtime -> clients.computeIfAbsent(runtime, this::adoptClient);
		}

		private Object adoptClient(Class<?> runtime) {
			if (closed) {
				throw new IllegalStateException("the MongoDB session is closed");
			}
			Class<?> type = runtime == MongodbRuntime.class ? MongodbRuntime.Client.class : Adopt.nested(runtime, "Client");
			Object adopted = Adopt.allocate(type);
			Adopt.set(adopted, "url", url);
			Adopt.set(adopted, "mongo", mongo);
			return adopted;
		}

		@Override
		public boolean owned() {
			return owned;
		}

		@Override
		public Object client() {
			return mongo;
		}

		@Override
		public Object runtimeClient() {
			return factory;
		}

		@Override
		public List<String> settings() {
			return List.of();
		}
	}
}
