import { ApiError, openStream } from "./api.ts";
import { readSse } from "./sse.ts";

const FIRST_PAUSE_MS = 1000;
const LONGEST_PAUSE_MS = 30_000;
/** Asking again would not help. */
const FINAL = ["NOT_AUTHENTICATED", "ORDER_NOT_FOUND", "NOT_FOUND"];

type Stream<T> = {
  path: string;
  /** The event that brings a new state, and how to find the state in it. */
  event: string;
  read: (data: string) => T;
  /** Nothing can happen any more. */
  isOver: (value: T) => boolean;
  onValue: (value: T) => void;
  /** The connection is gone, and a new one is on its way. The next `onValue` ends this. */
  onLost: () => void;
};

/**
 * Listens to an order or a group order until it is over, and connects again whenever the
 * connection breaks. Every connection begins with the state as it is now, so nothing is missed in
 * between. Throws an ApiError if there is no point in trying again.
 */
export async function follow<T>(
  { path, event: wanted, read, isOver, onValue, onLost }: Stream<T>,
  signal: AbortSignal,
  wait = pauseFor,
): Promise<void> {
  let pause = FIRST_PAUSE_MS;
  while (!signal.aborted) {
    try {
      for await (const { event, data } of readSse(await openStream(path, undefined, signal))) {
        if (signal.aborted) return;
        if (event !== wanted) continue;
        const value = read(data);
        onValue(value);
        pause = FIRST_PAUSE_MS;
        if (isOver(value)) return;
      }
    } catch (error) {
      if (signal.aborted) return;
      if (error instanceof ApiError) {
        if (FINAL.includes(error.code)) throw error;
        pause = Math.max(pause, error.retryAfterSeconds * 1000);
      }
    }
    onLost();
    await wait(pause, signal);
    pause = Math.min(pause * 2, LONGEST_PAUSE_MS);
  }
}

/** Ends early when nobody waits any more. */
export function pauseFor(ms: number, signal: AbortSignal): Promise<void> {
  return new Promise((resolve) => {
    const timer = setTimeout(resolve, ms);
    signal.addEventListener("abort", () => (clearTimeout(timer), resolve()), { once: true });
  });
}
