// Instrumentation (SPEC 13; D13): listeners and the opt-in JSON Lines recorder. The fields and the exclusions are the
// Python core's (vdbc-python/core/src/vecdsl/vdbc.py, "instrumentation"); the recorder writes the same keys
// (`timestamp_ns`, `program_sha256`, ...), so a study reads one format from every host.
import { createHash, randomBytes } from "node:crypto";
import { appendFileSync } from "node:fs";
import type { JsonValue, Listener, ResultKind, VdbcEvent } from "./api.js";

export type EventName = VdbcEvent["name"];
export type Outcome = "ok" | "failed" | "skipped" | "refused";
export type CacheOrigin = "hit" | "miss" | "aot";

/** The fields of SPEC 13, item 5, beyond those vdbc.d.ts declares; present only where the event has them. */
export interface EventExtra {
  readonly label?: string | null;
  readonly outcome?: Outcome | null;
  readonly provenance?: Readonly<Record<string, number>> | null;
  readonly calls?: readonly string[] | null;
  readonly cache?: CacheOrigin | null;
  readonly driver?: string | null;
  readonly driverVersion?: string | null;
  readonly transient?: boolean | null;
  readonly vendorErrorType?: string | null;
  readonly vendorErrorCode?: string | null;
}

/** One instrumentation event. It never holds bound values, vectors, records, hit keys or fields, credentials,
 * environment values, URLs, host names or vendor error messages (SPEC 13, items 3 and 5). */
export interface Event extends VdbcEvent, EventExtra {}

export interface EventFields extends EventExtra {
  readonly statementIndex?: number | null;
  readonly construct?: string | null;
  readonly kind?: ResultKind | null;
  readonly size?: number | null;
  readonly durationMs?: number | null;
  readonly codes?: readonly string[];
}

function nowNs(): bigint {
  return BigInt(Math.round((performance.timeOrigin + performance.now()) * 1_000_000));
}

const LISTENERS: Listener[] = [];

/** Register an instrumentation listener for every connection of the process. */
export function addListener(listener: Listener): void {
  LISTENERS.push(listener);
}

/** @internal The process-wide listeners (T-INS-2 reads their number). */
export function globalListeners(): readonly Listener[] {
  return LISTENERS;
}

export function emit(listeners: readonly Listener[], name: EventName, target = "", text: string | null = null,
  fields: EventFields = {}): void {
  const every = [...LISTENERS, ...listeners.filter((listener) => !LISTENERS.includes(listener))];
  if (every.length === 0) return;
  const sha = text === null ? null : createHash("sha256").update(text, "utf8").digest("hex");
  for (const listener of every) {
    const event: Event = {
      name, timestampNs: nowNs(), target, programSha256: sha,
      programText: text !== null && listener.includeProgramText ? text : null,
      statementIndex: fields.statementIndex ?? null, construct: fields.construct ?? null, kind: fields.kind ?? null,
      size: fields.size ?? null, durationMs: fields.durationMs ?? null, codes: [...(fields.codes ?? [])],
      label: fields.label ?? null, outcome: fields.outcome ?? null, provenance: fields.provenance ?? null,
      calls: fields.calls && fields.calls.length > 0 ? [...fields.calls] : null, cache: fields.cache ?? null,
      driver: fields.driver ?? null, driverVersion: fields.driverVersion ?? null, transient: fields.transient ?? null,
      vendorErrorType: fields.vendorErrorType ?? null, vendorErrorCode: fields.vendorErrorCode ?? null,
    };
    try {
      listener.onEvent(event);
    } catch {
      // a failing listener never changes the outcome of an operation
    }
  }
}

/** The JSON form of an event, with the keys the Python core writes. */
export function eventJson(event: VdbcEvent): { [key: string]: JsonValue | bigint } {
  const e = event as Event;
  const value: { [key: string]: JsonValue | bigint } = {
    name: e.name, timestamp_ns: e.timestampNs, target: e.target, program_sha256: e.programSha256,
    program_text: e.programText, statement_index: e.statementIndex, construct: e.construct, kind: e.kind, size: e.size,
    duration_ms: e.durationMs, codes: [...e.codes],
  };
  const extra: { [key: string]: JsonValue | undefined } = {
    label: e.label ?? null, outcome: e.outcome ?? null, provenance: e.provenance ? { ...e.provenance } : null,
    calls: e.calls ? [...e.calls] : null, cache: e.cache ?? null, driver: e.driver ?? null,
    driver_version: e.driverVersion ?? null, transient: e.transient ?? null,
    vendor_error_type: e.vendorErrorType ?? null, vendor_error_code: e.vendorErrorCode ?? null,
  };
  for (const [key, item] of Object.entries(extra)) if (item !== null && item !== undefined) value[key] = item;
  return value;
}

/** JSON text of a value that may hold bigints (written as JSON numbers). */
export function stringify(value: unknown): string {
  return JSON.stringify(value, (_key, item: unknown) => (typeof item === "bigint" ? `\u0000${item.toString()}\u0000` : item))
    .replace(/"\\u0000(-?\d+)\\u0000"/g, "$1");
}

/** The value of `v` on every line the JSON Lines recorder writes (SPEC 13, item 5). */
export const RECORDER_FORMAT = 1;

/** A random id per host process: the `session` of every recorded line. */
export const SESSION = randomBytes(8).toString("hex");

/** The core's opt-in recorder (SPEC 13, item 5): one JSON object per event and line, appended to a local file, each with
 * `v` (RECORDER_FORMAT), `session` (a random id per process) and `seq` (1, 2, ... per recorder). Register it with
 * `addListener` (every connection) or `Connection.addListener`, or set the environment variable `VECDSL_EVENTS` to the
 * file. Program text is written only when the constructor gets `includeProgramText` true, the participant's consent in
 * the study's code; there is no environment variable for it. */
export class JsonLinesRecorder implements Listener {
  readonly includeProgramText: boolean;
  readonly path: string;
  private seq = 0;

  constructor(path: string, includeProgramText = false) {
    this.path = path;
    this.includeProgramText = includeProgramText;
  }

  onEvent(event: VdbcEvent): void {
    this.seq++;
    const line = { v: RECORDER_FORMAT, session: SESSION, seq: this.seq, ...eventJson(event) };
    appendFileSync(this.path, stringify(line) + "\n", "utf8");
  }
}

export const EVENTS_ENV = "VECDSL_EVENTS";

const fromEnvironment = process.env[EVENTS_ENV];
if (fromEnvironment) addListener(new JsonLinesRecorder(fromEnvironment));
