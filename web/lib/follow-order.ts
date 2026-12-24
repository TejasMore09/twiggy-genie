import { ApiError, openStream, type Order } from "./api.ts";
import { readSse } from "./sse.ts";

const FIRST_PAUSE_MS = 1000;
const LONGEST_PAUSE_MS = 30_000;
/** Asking again would not help. */
const FINAL = ["NOT_AUTHENTICATED", "ORDER_NOT_FOUND", "NOT_FOUND"];

type Listener = {
  onOrder: (order: Order) => void;
  /** The connection is gone, and a new one is on its way. The next `onOrder` ends this. */
  onLost: () => void;
};

/** Nothing can happen any more to an order that arrived or was cancelled. */
export function isOver({ status }: Order): boolean {
  return status === "DELIVERED" || status === "CANCELLED";
}

/**
 * Listens to one order until it is over, and connects again whenever the connection breaks. Every
 * connection begins with the order as it is now, so nothing is missed in between. Throws an
 * ApiError if there is no point in trying again.
 */
export async function followOrder(
  id: string,
  { onOrder, onLost }: Listener,
  signal: AbortSignal,
  wait = pauseFor,
): Promise<void> {
  let pause = FIRST_PAUSE_MS;
  while (!signal.aborted) {
    try {
      const path = `/api/orders/${encodeURIComponent(id)}/events`;
      for await (const { event, data } of readSse(await openStream(path, undefined, signal))) {
        if (signal.aborted) return;
        if (event !== "order.updated") continue;
        const { order } = JSON.parse(data) as { order: Order };
        onOrder(order);
        pause = FIRST_PAUSE_MS;
        if (isOver(order)) return;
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
function pauseFor(ms: number, signal: AbortSignal): Promise<void> {
  return new Promise((resolve) => {
    const timer = setTimeout(resolve, ms);
    signal.addEventListener("abort", () => (clearTimeout(timer), resolve()), { once: true });
  });
}
