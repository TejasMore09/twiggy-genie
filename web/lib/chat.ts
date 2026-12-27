/**
 * The conversation with Genie, without any network or screen. A turn is what the user said and
 * everything that came back. Live events and a saved conversation lead to the same turns, so a
 * reloaded page looks exactly as before.
 */
import type {
  Cart,
  Conversation,
  Notice,
  Order,
  OrderStatus,
  PaymentMethod,
  VegType,
} from "./api.ts";
import type { SseEvent } from "./sse.ts";
import { rupees, toYou } from "./words.ts";

// The events are described in DESIGN.md section 10. They are not part of openapi.json, so
// tests/test_recorded_chat.py in the backend and chat.test.ts here share one recorded chat.

export type OfferedDish = {
  id: string;
  name: string;
  veg_type: VegType;
  spice_level: number;
  price: number;
  rating: number;
  /** Missing or null in a chat that was saved before 27 December. */
  allergens?: string[] | null;
};
export type OfferedPlace = {
  id: string;
  name: string;
  cuisine: string;
  /** These two are missing in a chat that was saved before 24 December. */
  rating?: number;
  distance_km?: number | null;
};
export type OfferedRow = {
  restaurant: OfferedPlace;
  dish: OfferedDish;
  eta_minutes: number;
  /** Genie has chosen this one, and it is in the cart. */
  is_pick?: boolean;
};
export type ListedDish = OfferedDish & Pick<OfferedRow, "eta_minutes" | "is_pick">;
export type Chip = { label: string; message: string };

export type Preview = {
  confirmation_id: string;
  /** 2 is the extra question: above ₹2,000, above the budget, or an allergen without data. */
  stage: 1 | 2;
  expires_at: string;
  cart: Cart;
  total: number;
  eta_minutes: number;
  payment_method: PaymentMethod;
  needs_second_confirmation: boolean;
  reasons: Notice[];
};

export type Usage = {
  tool_calls: number;
  llm_calls: number;
  input_tokens: number;
  output_tokens: number;
  cost_usd: number;
  latency_ms: number;
  model: string | null;
};

type EventData = {
  "turn.started": { session_id: string };
  decision: { kind: string; rule: string; reason: string };
  "tool.started": { call_id: string; name: string; args: Record<string, unknown> };
  "tool.finished": {
    call_id: string;
    ok: boolean;
    summary: string;
    latency_ms: number;
    error_code?: string;
  };
  "text.delta": { text: string };
  "cart.updated": { cart: Cart };
  comparison: { rows: OfferedRow[] };
  dishes: { restaurant: OfferedPlace; dishes: ListedDish[] };
  preview: { preview: Preview };
  "order.updated": { order: Order };
  suggestions: { chips: Chip[] };
  "turn.finished": Usage;
  error: { code: string; message: string; retryable: boolean };
};
export type ChatEvent = {
  [Name in keyof EventData]: { event: Name; data: EventData[Name] };
}[keyof EventData];

/** What the user sends: a message, or one of the two buttons. */
export type ChatInput =
  | { message: string }
  /** The checkout page also says how to pay. Without it, the last choice or the profile counts. */
  | { action: "preview"; payment_method?: PaymentMethod }
  | { action: "confirm"; confirmation_id: string };

export type Turn = {
  id: string;
  said: string;
  /** To send it again. Null for a turn from the server, which has already been answered. */
  input: ChatInput | null;
  text: string;
  events: ChatEvent[];
  /** `waiting`: sent, and nothing has come back. `lost`: the connection broke, but Genie goes on. */
  status: "waiting" | "answering" | "lost" | "done" | "failed";
  problem: string | null;
  /** The user spoke this message, so Genie reads the answer out. */
  byVoice: boolean;
};

export type Chat = {
  turns: Turn[];
  /** The only preview that Confirm would order now. */
  confirmationId: string | null;
};

export const NEW_CHAT: Chat = { turns: [], confirmationId: null };

/** The same words that the server saves for the two buttons. */
export function saidBy(input: ChatInput): string {
  if ("message" in input) return input.message;
  return input.action === "confirm" ? "Confirm" : "Show my order";
}

export function newTurn(id: string, input: ChatInput, byVoice = false): Turn {
  const said = saidBy(input);
  return { id, said, input, byVoice, text: "", events: [], status: "waiting", problem: null };
}

export function readEvent({ event, data }: SseEvent): ChatEvent {
  return { event, data: JSON.parse(data) } as ChatEvent;
}

export function addEvent(turn: Turn, event: ChatEvent): Turn {
  switch (event.event) {
    case "text.delta":
      return { ...turn, status: "answering", text: turn.text + event.data.text };
    case "error":
      return { ...turn, status: "failed", problem: event.data.message };
    case "turn.finished":
      return { ...turn, status: "done", events: [...turn.events, event] };
    default:
      return { ...turn, status: "answering", events: [...turn.events, event] };
  }
}

/** Replaces the turn with this id. A turn that has ended also decides what can be confirmed. */
export function updateTurn(chat: Chat, id: string, change: (turn: Turn) => Turn): Chat {
  const turns = chat.turns.map((turn) => (turn.id === id ? change(turn) : turn));
  const changed = turns.find((turn) => turn.id === id);
  // After a failure the server has forgotten the turn, so an earlier preview is still valid.
  if (changed?.status !== "done") return { ...chat, turns };
  return { turns, confirmationId: last(changed, "preview")?.preview.confirmation_id ?? null };
}

export function savedTurns(messages: Conversation["messages"]): Turn[] {
  const turns: Turn[] = [];
  for (const { role, content, created_at, trace } of messages) {
    if (role === "user") {
      const id = `${created_at} ${turns.length}`;
      turns.push({ ...newTurn(id, { message: content }), input: null, status: "done" });
      continue;
    }
    const turn = turns.at(-1);
    if (!turn) continue;
    turn.text = content;
    const saved = trace as { events: ChatEvent[]; usage: Usage } | null;
    if (saved) turn.events = [...saved.events, { event: "turn.finished", data: saved.usage }];
  }
  return turns;
}

/** What came with the last event of this name, if there was one. */
export function last<Name extends keyof EventData>(
  turn: Turn,
  name: Name,
): EventData[Name] | undefined {
  return turn.events.findLast((event) => event.event === name)?.data as
    | EventData[Name]
    | undefined;
}

/** An answer for a screen reader: the text, and what the card next to it says in short. */
export function aloud(turn: Turn): string {
  const parts = [turn.text];
  const dishes = last(turn, "comparison")?.rows.map(({ dish, restaurant }) => ({ dish, restaurant }));
  const list = last(turn, "dishes");
  const offered = dishes ?? list?.dishes.map((dish) => ({ dish, restaurant: list.restaurant })) ?? [];
  for (const { dish, restaurant } of offered) {
    parts.push(`${dish.name} from ${restaurant.name}, ${rupees(dish.price)}.`);
  }
  const preview = last(turn, "preview")?.preview;
  if (preview) {
    const lines = preview.cart.items.map(({ quantity, name }) => `${quantity} x ${name}`);
    parts.push(`${lines.join(", ")}. Total ${rupees(preview.total)}.`);
    if (preview.cart.discount > 0) parts.push(`You save ${rupees(preview.cart.discount)}.`);
    parts.push(`Arrives in about ${preview.eta_minutes} min.`);
    parts.push(...preview.reasons.map(({ message }) => toYou(message)));
  }
  return parts.join(" ");
}

export type Step = EventData["tool.started"] & { result?: EventData["tool.finished"] };

/** Every tool call with its result. A call without one is still running. */
export function stepsOf(turn: Turn): Step[] {
  const steps: Step[] = [];
  for (const { event, data } of turn.events) {
    if (event === "tool.started") steps.push({ ...data });
    if (event !== "tool.finished") continue;
    const step = steps.find(({ call_id }) => call_id === data.call_id);
    if (step) step.result = data;
  }
  return steps;
}

/** What Genie is doing before there is an answer, as far as the events tell. */
export function whatHappens(turn: Turn): string {
  if (turn.status === "waiting") return "Reading your message…";
  const reason = last(turn, "decision")?.reason;
  // Any other reason is about Genie's rules, and comes at the same time as the answer.
  const fitting = Number(reason?.match(/^(\d+) dishes fit\.$/)?.[1]);
  if (fitting === 1) return "One dish fits. Checking it for you…";
  if (fitting) return `${fitting} dishes fit. Choosing one for you…`;
  return reason ? "Writing the answer…" : "Working out what you would like…";
}

/** Did this turn use the confirmation to place an order? */
export function hasOrdered(turn: Turn, confirmationId: string): boolean {
  return (
    last(turn, "order.updated") !== undefined &&
    stepsOf(turn).some(
      ({ name, args }) => name === "place_order" && args.confirmation_id === confirmationId,
    )
  );
}

export type PreviewState = "newest" | "older" | "ordered" | "declined";

/**
 * Only the newest preview is a full card, and it stays one until it is ordered, declined or
 * replaced. Whether its button can order right now is another question, see `confirmationId`.
 */
export function previewState(turns: Turn[], confirmationId: string): PreviewState {
  // A failed turn did not happen for the server, so a preview in it cannot be ordered.
  const previews = turns.filter((turn) => turn.status !== "failed" && last(turn, "preview"));
  const isShownBy = (turn: Turn) => last(turn, "preview")?.preview.confirmation_id === confirmationId;
  const later = turns.slice(turns.findIndex(isShownBy) + 1);
  if (later.some((turn) => hasOrdered(turn, confirmationId))) return "ordered";
  const newest = previews.at(-1);
  if (!newest || !isShownBy(newest)) return "older";
  return later.some((turn) => last(turn, "decision")?.rule === "DECLINED") ? "declined" : "newest";
}

/**
 * Would the order still be the one on the card? The cart, the offer and the address can also be
 * changed next to the chat. The server checks the same again before it places anything.
 */
export function isSameCart(shown: Cart, now: Cart): boolean {
  const facts = ({ items, offer, discount, delivery_address: address }: Cart) => {
    const lines = items.map(({ dish_id, quantity, unit_price }) => [dish_id, quantity, unit_price]);
    const place = [address.address_line, address.locality, address.city];
    return JSON.stringify([lines.sort(), offer?.code, discount, place]);
  };
  return facts(shown) === facts(now);
}

export type Best = "cheapest" | "fastest" | "closest" | "best rated place";

/** What makes each offered dish stand out. Nothing stands out in a tie. */
export function bestOf(rows: OfferedRow[]): Map<string, Best[]> {
  const best = new Map<string, Best[]>();
  const award = (title: Best, value: (row: OfferedRow) => number | null | undefined) => {
    const values = rows.map(value).filter((number) => number != null);
    const lowest = Math.min(...values);
    const winners = rows.filter((row) => value(row) === lowest);
    if (rows.length < 2 || values.length < rows.length || winners.length > 1) return;
    const { id } = winners[0]!.dish;
    best.set(id, [...(best.get(id) ?? []), title]);
  };
  award("cheapest", (row) => row.dish.price);
  award("fastest", (row) => row.eta_minutes);
  award("closest", ({ restaurant }) => restaurant.distance_km);
  award("best rated place", ({ restaurant }) => restaurant.rating && -restaurant.rating);
  return best;
}

export type OrderProgress = { status: OrderStatus; minutesLeft: number; canCancel: boolean };

/**
 * Where an order is now. The server sends the time of every step, past and future, so the card
 * moves on by itself. Only a cancellation has to be told.
 */
export function progressOf(order: Order, now: number): OrderProgress {
  if (order.status === "CANCELLED") {
    return { status: "CANCELLED", minutesLeft: 0, canCancel: false };
  }
  const steps = order.timeline.map(({ status }) => status);
  const reached = order.timeline.filter(({ at }) => Date.parse(at) <= now).length - 1;
  // Our clock may be a little behind, but an order never goes back.
  const status = steps[Math.max(reached, steps.indexOf(order.status))]!;
  const minutes = Math.ceil(
    ((Date.parse(order.timeline.at(-1)!.at) - now) / 60_000) * order.simulation_speed,
  );
  return {
    status,
    minutesLeft: status === "DELIVERED" ? 0 : Math.min(order.eta_minutes, Math.max(1, minutes)),
    canCancel: now < Date.parse(order.cancel_before),
  };
}
