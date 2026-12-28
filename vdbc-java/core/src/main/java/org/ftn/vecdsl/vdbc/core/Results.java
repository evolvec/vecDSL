/*
 * VDBC 0.1 core for Java (io.github.evolvec.vecdsl:vecdsl-driver). Apache-2.0.
 */
package org.ftn.vecdsl.vdbc.core;

import java.util.ArrayList;
import java.util.Iterator;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.NoSuchElementException;
import java.util.Objects;
import java.util.Optional;
import java.util.OptionalLong;

import org.ftn.vecdsl.vdbc.ExecutionResult;
import org.ftn.vecdsl.vdbc.Hit;
import org.ftn.vecdsl.vdbc.ProvenanceEntry;
import org.ftn.vecdsl.vdbc.ResultSet;
import org.ftn.vecdsl.vdbc.StatementInfo;
import org.ftn.vecdsl.vdbc.StatementResult;
import org.ftn.vecdsl.vdbc.VdbcException;
import org.ftn.vecdsl.vdbc.spi.RawResult;

/**
 * The result model (SPEC 6.5, 6.6) and the normalization of a driver's raw result into it (SPEC 9.3): a port of the
 * Python core's {@code _rows}, {@code _payload} and {@code _result}.
 */
final class Results {

	private Results() {
	}

	static final String SKIPPED_REASON = "connection statements are not executed under VDBC";

	/** The rows of one ROWS result, materialized when the statement returned (D7). */
	static final class Rows implements ResultSet {
		private final List<Hit> hits;
		private int position;
		private final ScoreInfo scoreInfo;
		private final List<ColumnInfo> columns;
		private final List<Group> groups;
		private final Long total;
		private final Map<String, Object> aggregations;
		private boolean closed;
		private int fetchSize = 100;

		Rows(List<Hit> hits, ScoreInfo scoreInfo, List<ColumnInfo> columns, List<Group> groups, Long total,
				Map<String, Object> aggregations) {
			this.hits = List.copyOf(hits);
			this.scoreInfo = scoreInfo != null ? scoreInfo : new ScoreInfo(null, null, null, null, false, null);
			this.columns = List.copyOf(columns);
			this.groups = groups == null ? null : List.copyOf(groups);
			this.total = total;
			this.aggregations = aggregations;
		}

		private void open() {
			if (closed) {
				throw Errors.state("VS000", "the result set is closed");
			}
		}

		/** Every hit, whatever the position: for the adapter's views. */
		List<Hit> all() {
			return hits;
		}

		@Override
		public ScoreInfo scoreInfo() {
			return scoreInfo;
		}

		@Override
		public List<ColumnInfo> columns() {
			return columns;
		}

		@Override
		public long rowCount() {
			return hits.size();
		}

		@Override
		public void setFetchSize(int rows) {
			fetchSize = rows;
		}

		@Override
		public Optional<Hit> next() {
			open();
			if (position >= hits.size()) {
				return Optional.empty();
			}
			return Optional.of(hits.get(position++));
		}

		@Override
		public List<Hit> fetchMany(int size) {
			open();
			int count = size <= 0 ? fetchSize : size;
			int end = Math.min(hits.size(), position + count);
			List<Hit> rows = hits.subList(position, end);
			position = end;
			return List.copyOf(rows);
		}

		@Override
		public List<Hit> fetchAll() {
			open();
			List<Hit> rows = hits.subList(position, hits.size());
			position = hits.size();
			return List.copyOf(rows);
		}

		@Override
		public Optional<List<Group>> groups() {
			return Optional.ofNullable(groups);
		}

		@Override
		public OptionalLong total() {
			return total == null ? OptionalLong.empty() : OptionalLong.of(total);
		}

		@Override
		public Optional<Map<String, Object>> aggregations() {
			return Optional.ofNullable(aggregations);
		}

		@Override
		public void close() {
			closed = true;
		}

		@Override
		public Iterator<Hit> iterator() {
			return new Iterator<>() {
				@Override
				public boolean hasNext() {
					open();
					return position < hits.size();
				}

				@Override
				public Hit next() {
					return Rows.this.next().orElseThrow(NoSuchElementException::new);
				}
			};
		}
	}

	/** One statement's result: its info, kind and exactly one payload. */
	static final class Result implements StatementResult {
		private final StatementInfo info;
		private final Object payload;
		private final double elapsed;

		Result(StatementInfo info, Object payload, double elapsed) {
			this.info = info;
			this.payload = payload;
			this.elapsed = elapsed;
		}

		@Override
		public int index() {
			return info.index();
		}

		@Override
		public String label() {
			return info.label();
		}

		@Override
		public String construct() {
			return info.construct();
		}

		@Override
		public Kind kind() {
			return info.kind();
		}

		@Override
		public List<ProvenanceEntry> provenance() {
			return info.provenance();
		}

		@Override
		public double elapsedMillis() {
			return elapsed;
		}

		private Object expect(Kind kind) {
			if (info.kind() != kind) {
				throw Errors.state("VS001", "statement " + (info.label() != null ? info.label() : info.index())
						+ " has kind " + info.kind() + ", not " + kind);
			}
			return payload;
		}

		@Override
		public ResultSet rows() {
			return (ResultSet) expect(Kind.ROWS);
		}

		@Override
		public long count() {
			Map<String, Long> counts = counts();
			return counts.isEmpty() ? 0 : counts.values().iterator().next();
		}

		@Override
		public Map<String, Long> counts() {
			return ((RawResult.Counts) expect(Kind.COUNT)).counts();
		}

		@Override
		public List<Object> generatedKeys() {
			return ((RawResult.Counts) expect(Kind.COUNT)).generatedKeys();
		}

		@Override
		public Object value() {
			return expect(Kind.VALUE);
		}

		@Override
		@SuppressWarnings("unchecked")
		public Optional<Boolean> applied() {
			Map<String, Object> done = (Map<String, Object>) expect(Kind.DONE);
			return Optional.ofNullable((Boolean) done.get("applied"));
		}

		@Override
		@SuppressWarnings("unchecked")
		public Map<String, Object> details() {
			Map<String, Object> done = (Map<String, Object>) expect(Kind.DONE);
			return (Map<String, Object>) done.get("details");
		}

		@Override
		@SuppressWarnings("unchecked")
		public List<StatementResult> items() {
			return (List<StatementResult>) expect(Kind.BATCH);
		}

		@Override
		public String skippedReason() {
			return (String) expect(Kind.SKIPPED);
		}
	}

	/** The sequence of results of one execution (SPEC 6.5), with an error per failed position under CONTINUE. */
	static final class Execution implements ExecutionResult {
		private final List<Entry> entries;
		private int position;

		Execution(List<Entry> entries) {
			this.entries = List.copyOf(entries);
		}

		@Override
		public Optional<StatementResult> nextResult() {
			if (position >= entries.size()) {
				return Optional.empty();
			}
			Entry entry = entries.get(position++);
			if (entry.error() != null) {
				throw entry.error();
			}
			return Optional.of(entry.result());
		}

		@Override
		public List<StatementResult> results() {
			List<StatementResult> out = new ArrayList<>();
			for (Entry e : entries) {
				if (e.result() != null) {
					out.add(e.result());
				}
			}
			return out;
		}

		@Override
		public List<Entry> entries() {
			return entries;
		}

		@Override
		public StatementResult get(String label) {
			for (Entry e : entries) {
				if (Objects.equals(e.label(), label) && e.result() != null) {
					return e.result();
				}
			}
			throw new NoSuchElementException(label);
		}

		@Override
		public StatementResult get(int index) {
			for (Entry e : entries) {
				if (e.index() == index && e.result() != null) {
					return e.result();
				}
			}
			throw new NoSuchElementException(String.valueOf(index));
		}

		@Override
		public Iterator<StatementResult> iterator() {
			return results().iterator();
		}
	}

	// ------------------------------------------------------------------------------------------------ normalization

	private static Hit hit(RawResult.CandidateHit item, String keyField, boolean nativeScore) {
		if (item == null) {
			throw Errors.internal("the driver returned a null candidate hit");
		}
		return new Hit(item.key(), keyField, item.score(), nativeScore ? item.nativeScore() : null,
				item.fields() == null ? Map.of() : new LinkedHashMap<>(item.fields()), item.vectors(), item.highlight(),
				item.explanation());
	}

	static Rows rows(RawResult raw, Plan plan, Pipeline.Stmt statement, long maxRows, boolean nativeScore) {
		var collection = plan.collection();
		String keyField = collection != null ? collection.keyField() : "id";
		Long total = null;
		Map<String, Object> aggregations = null;
		RawResult inner = raw;
		if (raw instanceof RawResult.Windowed windowed) {
			total = windowed.total();
			aggregations = windowed.aggregations();
			inner = windowed.hits();
		}
		List<Hit> hits = new ArrayList<>();
		List<ResultSet.Group> groups = null;
		if (inner instanceof RawResult.Hits list) {
			for (RawResult.CandidateHit item : list.hits()) {
				hits.add(hit(item, keyField, nativeScore));
			}
		} else if (inner instanceof RawResult.Groups grouped) {
			groups = new ArrayList<>();
			for (Map.Entry<Object, List<RawResult.CandidateHit>> group : grouped.groups()) {
				List<Hit> members = new ArrayList<>();
				for (RawResult.CandidateHit item : group.getValue()) {
					members.add(hit(item, keyField, nativeScore));
				}
				groups.add(new ResultSet.Group(group.getKey(), List.copyOf(members)));
				hits.addAll(members);
			}
		} else {
			throw Errors.internal("statement " + label(plan) + " of kind ROWS returned "
					+ (raw == null ? "null" : raw.getClass().getSimpleName()) + ", not a list of hits");
		}
		if (maxRows > 0 && "Method Scroll".equals(plan.construct()) && hits.size() > maxRows) {
			hits = new ArrayList<>(hits.subList(0, (int) maxRows));
		}
		return new Rows(hits, statement.score, statement.columns, groups, total, aggregations);
	}

	private static String label(Plan plan) {
		return plan.label() != null ? plan.label() : String.valueOf(plan.index());
	}

	static Object payload(StatementResult.Kind kind, RawResult raw, Plan plan, Pipeline.Stmt statement, long maxRows,
			boolean nativeScore) {
		switch (kind) {
		case ROWS:
			return rows(raw, plan, statement, maxRows, nativeScore);
		case COUNT:
			if (raw instanceof RawResult.Counts counts) {
				// in the runtime's order: count() is the first named count
				return new RawResult.Counts(java.util.Collections.unmodifiableMap(new LinkedHashMap<>(counts.counts())),
						List.copyOf(counts.generatedKeys()));
			}
			if (raw instanceof RawResult.Value value && value.json() instanceof Number n
					&& !(n instanceof Double || n instanceof Float)) {
				return new RawResult.Counts(Map.of("count", n.longValue()));
			}
			throw Errors.internal("statement " + label(plan) + " of kind COUNT returned " + raw);
		case VALUE:
			if (raw instanceof RawResult.Value value) {
				return value.json();
			}
			if (raw instanceof RawResult.Nothing) {
				return null;
			}
			throw Errors.internal("statement " + label(plan) + " of kind VALUE returned " + raw);
		case DONE: {
			Map<String, Object> done = new LinkedHashMap<>();
			if (raw == null || raw instanceof RawResult.Nothing) {
				done.put("applied", null);
				done.put("details", Map.of());
			} else if (raw instanceof RawResult.Value value && value.json() instanceof Map<?, ?> map) {
				Object applied = map.get("applied");
				done.put("applied", applied instanceof Boolean b ? b : null);
				Map<String, Object> details = new LinkedHashMap<>();
				map.forEach((k, v) -> details.put(String.valueOf(k), v));
				done.put("details", details);
			} else if (raw instanceof RawResult.Value value && value.json() instanceof Boolean b) {
				done.put("applied", b);
				done.put("details", Map.of());
			} else if (raw instanceof RawResult.Value value) {
				done.put("applied", null);
				Map<String, Object> details = new LinkedHashMap<>();
				details.put("value", value.json());
				done.put("details", details);
			} else {
				throw Errors.internal("statement " + label(plan) + " of kind DONE returned " + raw);
			}
			return done;
		}
		default:
			throw Errors.internal("no payload for kind " + kind);
		}
	}

	/** The kinds of the contained queries (BatchQuery) or steps (Transaction) of a BATCH statement. */
	static List<StatementResult.Kind> childKinds(Map<String, Object> method) {
		Object steps = "BatchQuery".equals(method.get("$type")) ? method.get("queries") : method.get("methods");
		List<StatementResult.Kind> kinds = new ArrayList<>();
		for (Object step : Ir.list(steps)) {
			Map<String, Object> node = Ir.map(step);
			kinds.add(node != null ? Ir.kind(node) : StatementResult.Kind.VALUE);
		}
		return kinds;
	}

	static Result result(Plan plan, Pipeline.Stmt statement, RawResult raw, double elapsed, long maxRows,
			boolean nativeScore) {
		StatementInfo info = statement.info;
		if (info.kind() == StatementResult.Kind.BATCH) {
			List<StatementResult.Kind> kinds = childKinds(statement.method);
			List<StatementResult> items = new ArrayList<>();
			List<RawResult> values = raw instanceof RawResult.Batch batch ? batch.items() : List.of();
			for (int position = 0; position < values.size(); position++) {
				StatementResult.Kind kind = position < kinds.size() ? kinds.get(position) : StatementResult.Kind.VALUE;
				String construct = "Method " + statement.method.get("$type");
				StatementInfo child = new StatementInfo(info.index(), info.label(), construct, kind, List.of(),
						List.of(), List.of());
				Object payload;
				try {
					payload = payload(kind, values.get(position), plan, statement, maxRows, nativeScore);
				} catch (VdbcException e) {
					if (!"VI000".equals(e.getCode())) {
						throw e;
					}
					child = new StatementInfo(info.index(), info.label(), construct, StatementResult.Kind.VALUE,
							List.of(), List.of(), List.of());
					payload = values.get(position) instanceof RawResult.Value v ? v.json() : null;
				}
				items.add(new Result(child, payload, 0.0));
			}
			return new Result(info, List.copyOf(items), elapsed);
		}
		return new Result(info, payload(info.kind(), raw, plan, statement, maxRows, nativeScore), elapsed);
	}

	static Long size(StatementResult result) {
		return switch (result.kind()) {
		case ROWS -> result.rows().rowCount();
		case COUNT -> result.count();
		case BATCH -> (long) result.items().size();
		default -> null;
		};
	}
}
