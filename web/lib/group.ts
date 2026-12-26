import type { Group } from "./api.ts";
import { follow, pauseFor } from "./follow.ts";

type Listener = {
  onGroup: (group: Group) => void;
  onLost: () => void;
};

/** A closed group still waits for the host's order. */
export function isGroupOver({ status }: Group): boolean {
  return status !== "open" && status !== "closed";
}

/** Listens to one group order until it is over, see lib/follow.ts. */
export function followGroup(
  id: string,
  { onGroup, onLost }: Listener,
  signal: AbortSignal,
  wait = pauseFor,
): Promise<void> {
  const read = (data: string) => (JSON.parse(data) as { group: Group }).group;
  const path = `/api/groups/${encodeURIComponent(id)}/events`;
  const stream = { path, event: "group.updated", read, isOver: isGroupOver, onValue: onGroup, onLost };
  return follow(stream, signal, wait);
}

/** What the host sends to friends. The code in it is the only way in. */
export function joinLink(origin: string, code: string): string {
  return `${origin}/join/${encodeURIComponent(code)}`;
}

/** How many of this dish the person who looks at the page has chosen. */
export function ownQuantity({ members }: Group, dishId: string): number {
  const own = members.find(({ is_you }) => is_you);
  return own?.items.find(({ dish_id }) => dish_id === dishId)?.quantity ?? 0;
}

/** One sentence about where the group is, for the one who looks at it. */
export function groupStatus({ status, is_host, host_name, members }: Group): string {
  switch (status) {
    case "open":
      if (members.length === 1) return "Waiting for friends to join.";
      return is_host
        ? "When everybody has chosen, put the dishes in your cart."
        : `Choose what you like. ${host_name} orders for everybody.`;
    case "closed":
      return is_host
        ? "The dishes are in your cart. Nothing is ordered yet."
        : `${host_name} is checking out. The dishes can no longer be changed.`;
    case "ordered":
      return is_host ? "You have ordered for everybody." : `${host_name} has ordered.`;
    case "cancelled":
      return is_host ? "You cancelled this group order." : `${host_name} cancelled this group order.`;
    case "expired":
      return "The time is over, and nothing was ordered.";
  }
}
