import { readFileSync } from "node:fs";

import type { Page, Request } from "@playwright/test";

import type { Account, Cart, Conversation, ProfileOptions } from "../lib/api.ts";
import type { ChatEvent, Preview } from "../lib/chat.ts";

/** The types come from the real API, so these answers cannot drift away from it. */
export const ACCOUNT: Account = {
  email: "asha@example.com",
  profile: {
    display_name: "Asha",
    diet: "jain",
    allergens: ["peanut", "tree_nut"],
    unverified_allergens: ["sesame"],
    budget: 1500,
    city: "Pune",
    locality: "Kothrud",
    address_line: "12 Lane 4",
  },
};

const OPTIONS: ProfileOptions = {
  diets: ["veg", "eggetarian", "jain", "nonveg"],
  allergens: ["dairy", "egg", "fish", "gluten", "peanut", "shellfish", "soy", "tree_nut"],
  localities: {
    Bengaluru: ["City centre", "Indiranagar"],
    Pune: ["City centre", "Kothrud", "Viman Nagar"],
  },
};

/** A real conversation. backend/tests/test_recorded_chat.py keeps it up to date. */
const RECORDED = JSON.parse(readFileSync("e2e/recorded-chat.json", "utf8")) as {
  turns: { name: string; said: string; events: ChatEvent[] }[];
  cart: Cart;
  saved: Conversation;
};
export type TurnName = "comparison" | "preview" | "warning" | "placed" | "tracking" | "dishes";

/** The cart after the turn "preview": two of one dish. */
export const CART = RECORDED.cart;
export const EMPTY_CART: Cart = {
  ...CART,
  restaurant: null,
  items: [],
  subtotal: 0,
  total: 0,
  eta_minutes: null,
  warnings: [],
};
const RECORDED_AT = Date.parse(orderOf("placed").placed_at);

export function eventsOf(name: TurnName): ChatEvent[] {
  return structuredClone(RECORDED.turns.find((turn) => turn.name === name)!.events);
}

export function previewOf(name: "preview" | "warning"): Preview {
  const event = eventsOf(name).find(({ event }) => event === "preview")!;
  return (event.data as { preview: Preview }).preview;
}

export function orderOf(name: "placed" | "tracking") {
  const event = eventsOf(name).find(({ event }) => event === "order.updated")!;
  return (event.data as Extract<ChatEvent, { event: "order.updated" }>["data"]).order;
}

/** Moves every time of the recording to today, as if it had just happened. */
function today<T>(value: T): T {
  const text = JSON.stringify(value).replace(/\d{4}-\d\d-\d\dT[\d:.]+Z/g, (time) =>
    new Date(Date.parse(time) - RECORDED_AT + Date.now()).toISOString(),
  );
  return JSON.parse(text) as T;
}

export function sse(events: ChatEvent[]): string {
  return today(events)
    .map(({ event, data }) => `event: ${event}\ndata: ${JSON.stringify(data)}\n\n`)
    .join("");
}

/** A whole answer of Genie at once. */
export function answer(name: TurnName): Reply {
  return { body: sse(eventsOf(name)), headers: { "Content-Type": "text/event-stream" } };
}

/** The conversation as the server has saved it, up to and including this turn. */
export function savedUntil(name: TurnName): Reply {
  const turns = RECORDED.turns.findIndex((turn) => turn.name === name) + 1;
  const isOpen = name === "preview" || name === "warning";
  return {
    body: today({
      ...RECORDED.saved,
      messages: RECORDED.saved.messages.slice(0, 2 * turns),
      confirmation_id: isOpen ? previewOf(name).confirmation_id : null,
      is_answering: false,
    }),
  };
}
export const CHAT_PATH = `/api/chat/${RECORDED.saved.session_id}`;

type Reply = { status?: number; body?: unknown; headers?: Record<string, string>; delay?: number };
type Handler = Reply | ((request: Request) => Reply);

export function problem(status: number, code: string, message: string, hint = ""): Reply {
  return { status, body: { code, message, hint } };
}

export const SIGNED_OUT = problem(401, "NOT_AUTHENTICATED", "You are not logged in.");

/** Answers every call to the API. Returns the calls, such as "POST /api/auth/login". */
export async function playApi(page: Page, changes: Record<string, Handler> = {}) {
  const calls: { name: string; body: unknown }[] = [];
  const handlers: Record<string, Handler> = {
    "GET /api/me": SIGNED_OUT,
    "GET /api/profile/options": { body: OPTIONS },
    "GET /api/cart": { body: EMPTY_CART },
    ...changes,
  };
  await page.route("**/api/**", async (route) => {
    const request = route.request();
    const name = `${request.method()} ${new URL(request.url()).pathname}`;
    calls.push({ name, body: request.postDataJSON() });
    const handler = handlers[name] ?? problem(404, "NOT_FOUND", `The test does not play ${name}`);
    const reply = typeof handler === "function" ? handler(request) : handler;
    if (reply.delay) await new Promise((resolve) => setTimeout(resolve, reply.delay));
    await route
      .fulfill({
        status: reply.status ?? 200,
        headers: reply.headers,
        ...(typeof reply.body === "string"
          ? { body: reply.body, contentType: reply.headers?.["Content-Type"] ?? "text/html" }
          : reply.body === undefined
            ? {}
            : { json: reply.body }),
      })
      // The page may be gone before a slow answer is ready.
      .catch(() => {});
  });
  return { calls, handlers };
}

/** What the browser remembers from an earlier login, and from an earlier chat. */
export async function returning(page: Page, { withChat = false } = {}) {
  await page.addInitScript(
    (chat) => {
      if (sessionStorage.getItem("prepared")) return;
      sessionStorage.setItem("prepared", "1");
      localStorage.setItem("twiggy-returning", "1");
      if (chat) localStorage.setItem("twiggy-chat", chat);
    },
    withChat ? RECORDED.saved.session_id : null,
  );
}

/** A chat stream that the test feeds piece by piece, because `route.fulfill` sends all at once. */
export async function liveStream(page: Page) {
  await page.addInitScript(() => {
    const realFetch = window.fetch;
    window.fetch = async (input, init) => {
      if (input !== "/api/chat") return realFetch(input, init);
      const body = new ReadableStream<Uint8Array>({
        start(controller) {
          Object.assign(window, { chatStream: controller });
        },
      });
      return new Response(body, { headers: { "Content-Type": "text/event-stream" } });
    };
  });
  type Live = { chatStream: ReadableStreamDefaultController<Uint8Array> };
  return {
    send: (events: ChatEvent[]) =>
      page.evaluate(
        (text) => (window as unknown as Live).chatStream.enqueue(new TextEncoder().encode(text)),
        sse(events),
      ),
    breakOff: () =>
      page.evaluate(() => (window as unknown as Live).chatStream.error(new TypeError("network"))),
  };
}
