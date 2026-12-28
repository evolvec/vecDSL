/*
 * vecdsl-driver-mongodb for Java. Apache-2.0.
 */
package org.ftn.vecdsl.vdbc.driver.mongodb;

import java.io.ByteArrayOutputStream;
import java.io.DataInputStream;
import java.io.IOException;
import java.io.InputStream;
import java.io.OutputStream;
import java.net.InetAddress;
import java.net.ServerSocket;
import java.net.Socket;
import java.nio.ByteBuffer;
import java.nio.ByteOrder;
import java.util.ArrayList;
import java.util.List;
import java.util.Map;
import java.util.TreeMap;
import java.util.concurrent.CopyOnWriteArrayList;
import java.util.concurrent.atomic.AtomicInteger;

import org.bson.BsonArray;
import org.bson.BsonBinaryReader;
import org.bson.BsonBinaryWriter;
import org.bson.BsonDateTime;
import org.bson.BsonDocument;
import org.bson.BsonInt32;
import org.bson.BsonString;
import org.bson.codecs.BsonDocumentCodec;
import org.bson.codecs.DecoderContext;
import org.bson.codecs.EncoderContext;
import org.bson.io.BasicOutputBuffer;

/**
 * A wire-level stand-in for one mongod, enough for the MongoDB Java driver's handshake and the driver's own commands:
 * OP_QUERY and OP_MSG {@code hello}/{@code isMaster}, {@code ping}, {@code buildInfo}, {@code endSessions},
 * {@code listDatabases}, {@code listCollections}, {@code create} and {@code drop} (NamespaceNotFound for a missing
 * collection, as mongod answers), and any command named in {@link #fail} answered with that error. No authentication,
 * no data, no mongot: not an engine  (no MongoDB is needed). The Python driver's tests use
 * an in-process fake MongoClient instead (fake_mongo.py); the Java driver has no such seam, so this fake speaks the wire
 * protocol.
 */
final class FakeMongod implements AutoCloseable {

	static final String VERSION = "9.0.4";
	private static final int OP_REPLY = 1;
	private static final int OP_QUERY = 2004;
	private static final int OP_MSG = 2013;

	final ServerSocket socket;
	final List<String> commands = new CopyOnWriteArrayList<>();
	/** Command name -> {code, codeName, errmsg}: answered with ok 0. */
	final Map<String, Object[]> fail = new java.util.concurrent.ConcurrentHashMap<>();
	final Map<String, List<String>> collections = new TreeMap<>();
	private final AtomicInteger ids = new AtomicInteger(1);
	private final List<Socket> open = new CopyOnWriteArrayList<>();
	private volatile boolean closed;

	FakeMongod() throws IOException {
		socket = new ServerSocket(0, 50, InetAddress.getLoopbackAddress());
		Thread accept = new Thread(this::accept, "fake-mongod");
		accept.setDaemon(true);
		accept.start();
	}

	String uri() {
		return "mongodb://127.0.0.1:" + socket.getLocalPort() + "/";
	}

	private void accept() {
		while (!closed) {
			try {
				Socket s = socket.accept();
				open.add(s);
				Thread t = new Thread(() -> serve(s), "fake-mongod-connection");
				t.setDaemon(true);
				t.start();
			} catch (IOException e) {
				return;
			}
		}
	}

	private void serve(Socket s) {
		try (s; InputStream in = s.getInputStream(); OutputStream out = s.getOutputStream()) {
			DataInputStream data = new DataInputStream(in);
			while (!closed) {
				byte[] header = new byte[16];
				data.readFully(header);
				ByteBuffer h = ByteBuffer.wrap(header).order(ByteOrder.LITTLE_ENDIAN);
				int length = h.getInt();
				int request = h.getInt();
				h.getInt();
				int op = h.getInt();
				byte[] body = new byte[length - 16];
				data.readFully(body);
				ByteBuffer b = ByteBuffer.wrap(body).order(ByteOrder.LITTLE_ENDIAN);
				BsonDocument command;
				if (op == OP_QUERY) {
					b.getInt();
					while (b.get() != 0) {
						// the collection name, a cstring
					}
					b.getInt();
					b.getInt();
					command = read(b);
					write(out, OP_REPLY, request, reply(answer(command)));
				} else if (op == OP_MSG) {
					int flags = b.getInt();
					command = null;
					int end = body.length - ((flags & 1) != 0 ? 4 : 0);
					while (b.position() < end) {
						byte kind = b.get();
						if (kind == 0) {
							command = read(b);
						} else {
							int size = b.getInt();
							b.position(b.position() + size - 4);
						}
					}
					write(out, OP_MSG, request, msg(answer(command)));
				} else {
					return;
				}
			}
		} catch (IOException | RuntimeException e) {
			// the client went away
		}
	}

	private static BsonDocument read(ByteBuffer b) {
		int size = b.duplicate().order(ByteOrder.LITTLE_ENDIAN).getInt();
		byte[] bytes = new byte[size];
		b.get(bytes);
		try (BsonBinaryReader reader = new BsonBinaryReader(ByteBuffer.wrap(bytes))) {
			return new BsonDocumentCodec().decode(reader, DecoderContext.builder().build());
		}
	}

	private static byte[] bson(BsonDocument document) {
		BasicOutputBuffer buffer = new BasicOutputBuffer();
		try (BsonBinaryWriter writer = new BsonBinaryWriter(buffer)) {
			new BsonDocumentCodec().encode(writer, document, EncoderContext.builder().build());
		}
		return buffer.toByteArray();
	}

	private static byte[] reply(BsonDocument document) {
		byte[] doc = bson(document);
		ByteBuffer b = ByteBuffer.allocate(20 + doc.length).order(ByteOrder.LITTLE_ENDIAN);
		b.putInt(8).putLong(0).putInt(0).putInt(1).put(doc);
		return b.array();
	}

	private static byte[] msg(BsonDocument document) {
		byte[] doc = bson(document);
		ByteBuffer b = ByteBuffer.allocate(5 + doc.length).order(ByteOrder.LITTLE_ENDIAN);
		b.putInt(0).put((byte) 0).put(doc);
		return b.array();
	}

	private synchronized void write(OutputStream out, int op, int responseTo, byte[] payload) throws IOException {
		ByteBuffer h = ByteBuffer.allocate(16).order(ByteOrder.LITTLE_ENDIAN);
		h.putInt(16 + payload.length).putInt(ids.incrementAndGet()).putInt(responseTo).putInt(op);
		ByteArrayOutputStream all = new ByteArrayOutputStream();
		all.write(h.array());
		all.write(payload);
		out.write(all.toByteArray());
		out.flush();
	}

	private BsonDocument ok() {
		return new BsonDocument("ok", new org.bson.BsonDouble(1.0));
	}

	BsonDocument answer(BsonDocument command) {
		String name = command == null || command.isEmpty() ? "" : command.getFirstKey();
		String database = command != null && command.containsKey("$db") ? command.getString("$db").getValue() : "admin";
		commands.add(name);
		Object[] failure = fail.get(name);
		if (failure != null) {
			return new BsonDocument("ok", new org.bson.BsonDouble(0)).append("errmsg", new BsonString((String) failure[2]))
					.append("code", new BsonInt32((int) failure[0])).append("codeName", new BsonString((String) failure[1]));
		}
		switch (name.toLowerCase(java.util.Locale.ROOT)) {
		case "hello":
		case "ismaster":
			return ok().append("isWritablePrimary", org.bson.BsonBoolean.TRUE).append("ismaster", org.bson.BsonBoolean.TRUE)
					.append("helloOk", org.bson.BsonBoolean.TRUE).append("maxBsonObjectSize", new BsonInt32(16777216))
					.append("maxMessageSizeBytes", new BsonInt32(48000000)).append("maxWriteBatchSize", new BsonInt32(100000))
					.append("localTime", new BsonDateTime(System.currentTimeMillis()))
					.append("logicalSessionTimeoutMinutes", new BsonInt32(30)).append("connectionId", new BsonInt32(1))
					.append("minWireVersion", new BsonInt32(0)).append("maxWireVersion", new BsonInt32(25))
					.append("readOnly", org.bson.BsonBoolean.FALSE);
		case "ping":
		case "endsessions":
			return ok();
		case "buildinfo":
			return ok().append("version", new BsonString(VERSION));
		case "listdatabases": {
			BsonArray found = new BsonArray();
			for (String db : collections.keySet()) {
				found.add(new BsonDocument("name", new BsonString(db)));
			}
			return ok().append("databases", found);
		}
		case "listcollections": {
			BsonArray batch = new BsonArray();
			for (String c : collections.getOrDefault(database, List.of())) {
				batch.add(new BsonDocument("name", new BsonString(c)).append("type", new BsonString("collection")));
			}
			return ok().append("cursor", new BsonDocument("id", new org.bson.BsonInt64(0)).append("ns", new BsonString(
					database + ".$cmd.listCollections")).append("firstBatch", batch));
		}
		case "create": {
			String collection = command.getString("create").getValue();
			List<String> names = collections.computeIfAbsent(database, k -> new ArrayList<>());
			if (names.contains(collection)) {
				return new BsonDocument("ok", new org.bson.BsonDouble(0)).append("errmsg", new BsonString("Collection "
						+ database + "." + collection + " already exists.")).append("code", new BsonInt32(48)).append(
								"codeName", new BsonString("NamespaceExists"));
			}
			names.add(collection);
			return ok();
		}
		case "drop": {
			String collection = command.getString("drop").getValue();
			List<String> names = collections.getOrDefault(database, new ArrayList<>());
			if (!names.remove(collection)) {
				return new BsonDocument("ok", new org.bson.BsonDouble(0)).append("errmsg", new BsonString("ns not found"))
						.append("code", new BsonInt32(26)).append("codeName", new BsonString("NamespaceNotFound"));
			}
			return ok();
		}
		default:
			return new BsonDocument("ok", new org.bson.BsonDouble(0)).append("errmsg", new BsonString("no such command: '"
					+ name + "' (the fake)")).append("code", new BsonInt32(59)).append("codeName", new BsonString(
							"CommandNotFound"));
		}
	}

	@Override
	public void close() throws IOException {
		closed = true;
		socket.close();
		for (Socket s : open) {
			s.close();
		}
	}
}
