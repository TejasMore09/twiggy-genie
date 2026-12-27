import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";

import type { Conversation, Order } from "./api.ts";
import {
  addEvent,
  aloud,
  bestOf,
  hasOrdered,
  isSameCart,
  last,
  NEW_CHAT,
  newTurn,
  previewState,
  progressOf,
  readEvent,
  savedTurns,
  stepsOf,
  updateTurn,
  whatHappens,
  type Chat,
  type ChatEvent,
  type OfferedRow,
} from "./chat.ts";

type Recorded = {
  turns: { name: string; said: string; events: ChatEvent[] }[];
  saved: Conversation;
};
const path = new URL("../e2e/recorded-chat.json", import.meta.url);
const recorded = JSON.parse(readFileSync(path, "utf8")) as Recorded;

function play(chat: Chat, name: string, change = (events: ChatEvent[]) => events): Chat {
  const { said, events } = recorded.turns.find((turn) => turn.name === name)!;
  chat = { ...chat, turns: [...chat.turns, newTurn(name, { message: said })] };
  for (const { event, data } of change(events)) {
    // These two only count the live events, and nothing on the page uses them.
    const sent = { event, data: JSON.stringify({ ...data, turn_id: undefined, seq: undefined }) };
    chat = updateTurn(chat, name, (turn) => addEvent(turn, readEvent(sent)));
  }
  return chat;
}

const played = recorded.turns.reduce((chat, { name }) => play(chat, name), NEW_CHAT);
const turn = (name: string) => played.turns.find(({ id }) => id === name)!;

test("a reloaded chat looks as it did live", () => {
  const seen = ({ turns }: Pick<Chat, "turns">) =>
    turns.map((turn) => ({
      said: turn.said,
      text: turn.text,
      status: turn.status,
      steps: stepsOf(turn),
      cards: (["comparison", "dishes", "preview", "order.updated"] as const).map((name) =>
        last(turn, name),
      ),
      chips: last(turn, "suggestions"),
      usage: last(turn, "turn.finished")?.latency_ms,
    }));
  const saved = seen({ turns: savedTurns(recorded.saved.messages) });
  assert.equal(saved.length, 6);
  assert.deepEqual(saved, seen(played));
  assert.equal(saved[0]!.steps.every(({ result }) => result?.ok), true);
});

test("a running step has no result yet", () => {
  const running = play(NEW_CHAT, "comparison", (events) => events.slice(0, 2)).turns[0]!;
  assert.equal(running.status, "answering");
  assert.deepEqual(
    stepsOf(running).map(({ name, result }) => [name, result]),
    [["view_cart", undefined]],
  );
});

test("before the answer, the line says how far Genie is", () => {
  const sent = newTurn("t", { message: "dosa" });
  assert.equal(whatHappens(sent), "Reading your message…");
  const started = addEvent(sent, { event: "turn.started", data: { session_id: "s" } });
  assert.equal(whatHappens(started), "Working out what you would like…");
  const decided = (reason: string) =>
    whatHappens(addEvent(started, { event: "decision", data: { kind: "act", rule: "P8", reason } }));
  assert.equal(decided("29 dishes fit."), "29 dishes fit. Choosing one for you…");
  assert.equal(decided("1 dishes fit."), "One dish fits. Checking it for you…");
  // A reason that is not written for the user stays behind "Why".
  assert.equal(decided("The user chose an offered dish."), "Writing the answer…");
});

test("only the newest preview can be confirmed", () => {
  const first = play(NEW_CHAT, "preview");
  const { preview } = last(first.turns[0]!, "preview")!;
  assert.equal(first.confirmationId, preview.confirmation_id);

  const second = play(first, "warning");
  assert.equal(last(second.turns[1]!, "preview")!.preview.stage, 2);
  assert.notEqual(second.confirmationId, preview.confirmation_id);
  assert.equal(second.confirmationId, last(second.turns[1]!, "preview")!.preview.confirmation_id);

  assert.equal(play(second, "placed").confirmationId, null);
  // Any other message ends it too.
  assert.equal(play(second, "dishes").confirmationId, null);
});

test("if a turn shows two previews, the last one counts", () => {
  const [again] = recorded.turns.find(({ name }) => name === "warning")!.events.filter(
    ({ event }) => event === "preview",
  );
  const both = play(NEW_CHAT, "preview", (events) => [...events.slice(0, -1), again!, events.at(-1)!]);
  assert.equal(last(both.turns[0]!, "preview")!.preview.stage, 2);
  assert.equal(both.confirmationId, last(both.turns[0]!, "preview")!.preview.confirmation_id);
});

test("while Genie answers, and after a failure, the preview stays valid", () => {
  const first = play(NEW_CHAT, "preview");
  const running = play(first, "warning", (events) => events.slice(0, -1));
  assert.equal(running.confirmationId, first.confirmationId);

  const error = { code: "LLM_UNAVAILABLE", message: "Genie is very busy.", retryable: true };
  const failed = play(first, "dishes", (events) => [events[0]!, { event: "error", data: error }]);
  assert.equal(failed.confirmationId, first.confirmationId);
  assert.equal(failed.turns[1]!.status, "failed");
  assert.equal(failed.turns[1]!.problem, "Genie is very busy.");
});

test("which confirmation placed the order", () => {
  const id = (name: string) => last(turn(name), "preview")!.preview.confirmation_id;
  assert.equal(hasOrdered(turn("placed"), id("warning")), true);
  assert.equal(hasOrdered(turn("placed"), id("preview")), false);
  // The first yes only led to the second question.
  assert.equal(hasOrdered(turn("warning"), id("preview")), false);
  // Asking where an order is places nothing.
  assert.equal(hasOrdered(turn("tracking"), id("warning")), false);
});

test("a changed cart is noticed, whatever the order of the dishes", () => {
  const { cart } = last(turn("preview"), "preview")!.preview;
  const line = cart.items[0]!;
  const tea = { ...line, dish_id: "D9999" };
  assert.equal(isSameCart(cart, { ...cart, warnings: [] }), true);
  assert.equal(
    isSameCart({ ...cart, items: [line, tea] }, { ...cart, items: [tea, line] }),
    true,
  );
  for (const items of [
    [],
    [line, tea],
    [{ ...line, quantity: line.quantity + 1 }],
    [{ ...line, unit_price: line.unit_price + 1 }],
  ]) {
    assert.equal(isSameCart(cart, { ...cart, items }), false);
  }
  const [offer] = cart.available_offers;
  const elsewhere = { ...cart.delivery_address, address_line: "4th floor, Phoenix Road" };
  for (const change of [{ offer }, { discount: 45 }, { delivery_address: elsewhere }]) {
    assert.equal(isSameCart(cart, { ...cart, ...change }), false);
  }
});

test("a screen reader hears what an offer saves", () => {
  const turn = play(NEW_CHAT, "preview").turns[0]!;
  assert.ok(!aloud(turn).includes("You save"));
  last(turn, "preview")!.preview.cart.discount = 45;
  assert.ok(aloud(turn).includes("You save ₹45."));
});

test("the best of a comparison, and nobody in a tie", () => {
  const row = (id: string, price: number, eta_minutes: number, rating?: number, km?: number) =>
    ({
      dish: { id, price },
      eta_minutes,
      restaurant: { rating, distance_km: km },
    }) as OfferedRow;
  assert.deepEqual(
    [...bestOf([row("a", 100, 30, 4.5, 2), row("b", 200, 20, 4.5, 3), row("c", 300, 40, 4, 1)])],
    [
      ["a", ["cheapest"]],
      ["b", ["fastest"]],
      ["c", ["closest"]],
    ],
  );
  assert.deepEqual(
    [...bestOf([row("a", 100, 20, 4, 1), row("b", 200, 30, 5, 2)])],
    [
      ["a", ["cheapest", "fastest", "closest"]],
      ["b", ["best rated place"]],
    ],
  );
  assert.equal(bestOf([row("a", 100, 20, 4, 1)]).size, 0);
  // A chat that was saved before there were ratings and distances.
  assert.deepEqual([...bestOf([row("a", 100, 20), row("b", 100, 30)])], [["a", ["fastest"]]]);
});

test("which preview is a card, and what became of the others", () => {
  const id = (name: string) => last(turn(name), "preview")!.preview.confirmation_id;
  const states = (chat: Chat) =>
    [id("preview"), id("warning")].map((confirmation) => previewState(chat.turns, confirmation));
  const first = play(NEW_CHAT, "preview");
  assert.equal(previewState(first.turns, id("preview")), "newest");
  const running = play(NEW_CHAT, "preview", (events) => events.slice(0, -1));
  assert.equal(previewState(running.turns, id("preview")), "newest");
  // Any other message does not replace the card.
  assert.equal(previewState(play(first, "dishes").turns, id("preview")), "newest");

  const second = play(first, "warning");
  assert.deepEqual(states(second), ["older", "newest"]);
  assert.deepEqual(states(play(second, "placed")), ["older", "ordered"]);

  const decision = { kind: "confirm", rule: "DECLINED", reason: "" };
  const no = play(first, "dishes", (events) => [
    { event: "decision", data: decision },
    ...events.filter(({ event }) => event !== "decision"),
  ]);
  assert.equal(previewState(no.turns, id("preview")), "declined");

  // The server has forgotten a failed turn, and with it the preview.
  const error = { code: "INTERNAL_ERROR", message: "Sorry.", retryable: true };
  const failed = play(first, "warning", (events) => [
    ...events.slice(0, -1),
    { event: "error", data: error },
  ]);
  assert.deepEqual(states(failed), ["newest", "older"]);
});

test("an order moves on without new events", () => {
  const { order } = last(turn("placed"), "order.updated")!;
  const at = (minutes: number) =>
    progressOf(order, Date.parse(order.placed_at) + (minutes * 60_000) / order.simulation_speed);
  // The phone's clock may run a little behind.
  assert.deepEqual(at(-1), { status: "PLACED", minutesLeft: order.eta_minutes, canCancel: true });
  assert.equal(at(3).status, "ACCEPTED");
  assert.equal(at(3).minutesLeft, order.eta_minutes - 3);
  assert.deepEqual([at(7.9).canCancel, at(8).canCancel], [true, false]);
  assert.equal(at(8).status, "PREPARING");
  assert.deepEqual(at(order.eta_minutes), {
    status: "DELIVERED",
    minutesLeft: 0,
    canCancel: false,
  });

  // The server has already seen the next step.
  const accepted: Order = { ...order, status: "ACCEPTED" };
  assert.equal(progressOf(accepted, Date.parse(order.placed_at)).status, "ACCEPTED");

  const cancelled: Order = {
    ...order,
    status: "CANCELLED",
    timeline: [order.timeline[0]!, { status: "CANCELLED", at: order.timeline[1]!.at }],
  };
  assert.deepEqual(progressOf(cancelled, Date.parse(order.placed_at)), {
    status: "CANCELLED",
    minutesLeft: 0,
    canCancel: false,
  });
});

test("a screen reader hears what is on the card", () => {
  const heard = (name: string) => aloud(play(NEW_CHAT, name).turns[0]!);
  const card = last(play(NEW_CHAT, "comparison").turns[0]!, "comparison")!;
  for (const { dish, restaurant } of card.rows) {
    assert.ok(heard("comparison").includes(`${dish.name} from ${restaurant.name}, ₹${dish.price}.`));
  }
  const list = last(play(NEW_CHAT, "dishes").turns[0]!, "dishes")!;
  for (const { name } of list.dishes) {
    assert.ok(heard("dishes").includes(`${name} from ${list.restaurant.name}`));
  }
  const { cart, eta_minutes } = last(play(NEW_CHAT, "preview").turns[0]!, "preview")!.preview;
  for (const part of [
    `2 x ${cart.items[0]!.name}. Total ₹456.`,
    `about ${eta_minutes} min`,
    "exceeds your budget ₹250",
    "does not track sesame",
  ]) {
    assert.ok(heard("preview").includes(part), part);
  }
  // Without a card, it is only the text.
  assert.equal(aloud({ ...newTurn("a", { message: "hi" }), text: "Hello." }), "Hello.");
});
