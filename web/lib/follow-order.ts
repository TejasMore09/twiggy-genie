import type { Order } from "./api.ts";
import { follow, pauseFor } from "./follow.ts";

type Listener = {
  onOrder: (order: Order) => void;
  onLost: () => void;
};

/** Nothing can happen any more to an order that arrived or was cancelled. */
export function isOver({ status }: Order): boolean {
  return status === "DELIVERED" || status === "CANCELLED";
}

/** Listens to one order until it is over, see lib/follow.ts. */
export function followOrder(
  id: string,
  { onOrder, onLost }: Listener,
  signal: AbortSignal,
  wait = pauseFor,
): Promise<void> {
  const read = (data: string) => (JSON.parse(data) as { order: Order }).order;
  const path = `/api/orders/${encodeURIComponent(id)}/events`;
  const stream = { path, event: "order.updated", read, isOver, onValue: onOrder, onLost };
  return follow(stream, signal, wait);
}
