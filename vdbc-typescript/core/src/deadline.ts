// Core-owned deadlines (SPEC 6.3, item 13; 6.4, "Execution", item 6; D33). A port of
// vdbc-python/core/src/vecdsl/_deadline.py.
//
// Every API entry point that can block on a vendor SDK races the SDK's promise against a timer the core owns. On expiry
// the caller's promise settles at once and the SDK's promise is abandoned: it stays pending until the SDK settles it
// (its result is discarded), and the AbortSignal the driver received is aborted, so an SDK that honours a signal stops
// its request. The connection remembers the abandoned promise, and the next call on the connection waits for it within
// its own deadline instead of running a second call on the same client (SPEC 6.3, item 12).
//
// Cost of an abandoned call: a pending promise, its closures and the vendor's socket, until the SDK settles it or the
// owned client is closed by close(). No thread. A pending socket that the SDK keeps referenced keeps the Node process
// alive until it settles; close() of an owned client releases it.

export const DEFAULTS = {
  "deadline.connectMs": 60_000,
  "deadline.statementMs": 600_000,
  "deadline.validMs": 30_000,
  "deadline.closeMs": 30_000,
  "deadline.prepareMs": 300_000,
} as const;

export type DeadlineKey = keyof typeof DEFAULTS;
export const KEYS = Object.keys(DEFAULTS) as DeadlineKey[];
/** When the driver passes setTimeout to the SDK (features().timeout "vendor"), the core waits this much longer. */
export const VENDOR_GRACE_MS = 2_000;
/** After cancel(), the time the driver has to stop the vendor call before the core abandons it with VT002. */
export const CANCEL_GRACE_MS = 2_000;
/** The time close() waits for an abandoned call before it closes the client under it. */
export const CLOSE_GRACE_MS = 2_000;

/** A connection idle for this long may have been closed by its server (the shortest limit of the engines is Qdrant's 5 s). */
export const IDLE_MS = 1_000;

/**
 * Lets Node read what arrived while the application or a synchronous step held the event loop. A client learns only then
 * that the server closed an idle connection; without it the next statement goes out on the closed one and fails. The first
 * turn may end before the sockets are polled, and a socket closes in the turn after the one that read its end.
 */
export async function pollSockets(): Promise<void> {
  for (let turn = 0; turn < 3; turn += 1) await new Promise<void>((resolve) => { setImmediate(resolve); });
}

/** The deadlines of one connection (milliseconds). */
export class Deadlines {
  readonly connectMs: number;
  readonly statementMs: number;
  readonly validMs: number;
  readonly closeMs: number;
  readonly prepareMs: number;

  constructor(options?: Readonly<Record<string, unknown>> | null) {
    const values: Record<string, number> = { ...DEFAULTS };
    for (const key of KEYS) {
      const value = options?.[key];
      if (value === undefined || value === null) continue;
      if (typeof value !== "number" || !Number.isFinite(value) || value <= 0) {
        throw new RangeError(`the option ${key} is a positive number of milliseconds, not ${JSON.stringify(value)}`);
      }
      values[key] = Math.floor(value);
    }
    this.connectMs = values["deadline.connectMs"] as number;
    this.statementMs = values["deadline.statementMs"] as number;
    this.validMs = values["deadline.validMs"] as number;
    this.closeMs = values["deadline.closeMs"] as number;
    this.prepareMs = values["deadline.prepareMs"] as number;
  }
}

export type Outcome<T> = { readonly kind: "done"; readonly value: T } | { readonly kind: "failed"; readonly error: unknown }
  | { readonly kind: "deadline" } | { readonly kind: "cancelled" };

/** Wait for `work` until `end` (a Date.now() value); after `cancel` aborts, until CANCEL_GRACE_MS later at most. */
export async function race<T>(work: Promise<T>, end: number, cancel?: AbortSignal): Promise<Outcome<T>> {
  const timers: NodeJS.Timeout[] = [];
  let onAbort: (() => void) | null = null;
  try {
    const settled = work.then((value): Outcome<T> => ({ kind: "done", value }), (error: unknown): Outcome<T> => ({ kind: "failed", error }));
    const expired = new Promise<Outcome<T>>((resolve) => {
      timers.push(setTimeout(() => resolve({ kind: "deadline" }), Math.max(0, end - Date.now())));
    });
    const racers = [settled, expired];
    if (cancel !== undefined) {
      racers.push(new Promise<Outcome<T>>((resolve) => {
        const grace = (): void => {
          timers.push(setTimeout(() => resolve({ kind: "cancelled" }), CANCEL_GRACE_MS));
        };
        if (cancel.aborted) grace();
        else {
          onAbort = grace;
          cancel.addEventListener("abort", grace, { once: true });
        }
      }));
    }
    return await Promise.race(racers);
  } finally {
    for (const timer of timers) clearTimeout(timer);
    if (onAbort !== null && cancel !== undefined) cancel.removeEventListener("abort", onAbort);
  }
}

export function endAfter(milliseconds: number): number {
  return Date.now() + milliseconds;
}

export function positiveMs(value: number | null | undefined, fallback: number): number {
  return value !== null && value !== undefined && value > 0 ? value : fallback;
}

/** A promise that never rejects (an abandoned call is awaited only to know that it ended). */
export function quiet(work: Promise<unknown>): Promise<void> {
  return work.then(() => undefined, () => undefined);
}
