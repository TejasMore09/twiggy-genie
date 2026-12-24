import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { beforeEach, test } from "node:test";

import { ApiError, type Order, type OrderStatus } from "./api.ts";
import { followOrder } from "./follow-order.ts";

const path = new URL("../e2e/recorded-chat.json", import.meta.url);
const order = JSON.parse(readFileSync(path, "utf8"))
  .turns.flatMap(({ events }: { events: { event: string; data: { order: Order } }[] }) => events)
  .find(({ event }: { event: string }) => event === "order.updated").data.order as Order;

type Answer = Response | Error;
let answers: Answer[] = [];
let asked: { url: string; method: string }[] = [];
let log: string[] = [];
let page = new AbortController();

beforeEach(() => {
  answers = [];
  asked = [];
  log = [];
  page = new AbortController();
  globalThis.fetch = async (url, init) => {
    asked.push({ url: String(url), method: init?.method ?? "GET" });
    const answer = answers.shift();
    if (!answer) {
      // Otherwise it would ask again without end.
      page.abort();
      throw new Error("The test plays no further answer");
    }
    if (answer instanceof Error) throw answer;
    return answer;
  };
});

/** A stream that ends after these events, as if the server had gone away. */
function stream(...statuses: OrderStatus[]): Response {
  const text = statuses
    .map((status) => JSON.stringify({ order: { ...order, status } }))
    .map((data) => `event: order.updated\ndata: ${data}\n\n`)
    .join(": ping\n\n");
  return new Response(text, { headers: { "Content-Type": "text/event-stream" } });
}

function refusal(status: number, code: string, headers = {}): Response {
  return Response.json({ code, message: "No.", hint: "" }, { status, headers });
}

function follow(): Promise<void> {
  return followOrder(
    order.id,
    { onOrder: ({ status }) => log.push(status), onLost: () => log.push("lost") },
    page.signal,
    async (ms) => void log.push(`wait ${ms}`),
  );
}

test("listens until the order has arrived", async () => {
  answers = [stream("PLACED", "ACCEPTED", "DELIVERED")];
  await follow();
  assert.deepEqual(log, ["PLACED", "ACCEPTED", "DELIVERED"]);
  assert.deepEqual(asked, [{ url: `/api/orders/${order.id}/events`, method: "GET" }]);
});

test("connects again after a lost connection, with longer and longer pauses", async () => {
  answers = [
    stream("PLACED"),
    new TypeError("network"),
    refusal(500, "INTERNAL"),
    stream("PREPARING"),
    stream("CANCELLED"),
  ];
  await follow();
  assert.deepEqual(log, [
    "PLACED", "lost", "wait 1000",
    "lost", "wait 2000",
    "lost", "wait 4000",
    // It worked, so the pauses begin from the start.
    "PREPARING", "lost", "wait 1000",
    "CANCELLED",
  ]);
});

test("the pauses have an upper limit", async () => {
  answers = [...Array.from({ length: 8 }, () => new TypeError("network")), stream("DELIVERED")];
  await follow();
  const waits = log.filter((line) => line.startsWith("wait")).map((line) => Number(line.slice(5)));
  assert.deepEqual(waits, [1000, 2000, 4000, 8000, 16_000, 30_000, 30_000, 30_000]);
});

test("waits as long as the server asks for", async () => {
  answers = [refusal(429, "RATE_LIMITED", { "Retry-After": "42" }), stream("DELIVERED")];
  await follow();
  assert.deepEqual(log, ["lost", "wait 42000", "DELIVERED"]);
});

for (const [status, code] of [[401, "NOT_AUTHENTICATED"], [404, "ORDER_NOT_FOUND"]] as const) {
  test(`does not ask again after ${code}`, async () => {
    answers = [refusal(status, code)];
    await assert.rejects(follow(), (error) => error instanceof ApiError && error.code === code);
    assert.deepEqual([log, asked.length], [[], 1]);
  });
}

test("stops when the page is closed", async () => {
  answers = [stream("PLACED", "ACCEPTED"), stream("DELIVERED")];
  const following = followOrder(
    order.id,
    { onOrder: ({ status }) => (log.push(status), page.abort()), onLost: () => log.push("lost") },
    page.signal,
  );
  await following;
  assert.deepEqual([log, asked.length], [["PLACED"], 1]);
});

test("a page that is closed during a pause does not wait for its end", async () => {
  answers = [new TypeError("network")];
  const started = Date.now();
  const following = followOrder(
    order.id,
    { onOrder: () => {}, onLost: () => setTimeout(() => page.abort(), 10) },
    page.signal,
  );
  await following;
  assert.ok(Date.now() - started < 500);
  assert.equal(asked.length, 1);
});
