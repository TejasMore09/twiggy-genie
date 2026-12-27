import { readFileSync } from "node:fs";

import type { Page, Request } from "@playwright/test";

import type {
  Account,
  Address,
  Cart,
  Conversation,
  Dish,
  Group,
  GroupMenu,
  HomeView,
  Menu,
  NewAccessKey,
  Order,
  ProfileOptions,
  SearchResult,
} from "../lib/api.ts";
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
    phone: "+919876543210",
    payment_preference: "pay_on_delivery",
    reply_language: "match",
  },
  is_demo: false,
};

export const HOUSE: Address = {
  id: "a1",
  label: "Home",
  address_line: "12 Lane 4",
  locality: "Kothrud",
  city: "Pune",
  is_default: true,
};
export const OFFICE: Address = {
  id: "a2",
  label: "Office",
  address_line: "4th floor, Phoenix Road",
  locality: "Viman Nagar",
  city: "Pune",
  is_default: false,
};

/** Not a real key. */
export const ACCESS_KEY: NewAccessKey = {
  id: "k1",
  name: "Claude",
  prefix: "twg_example0",
  token: `twg_example0${"0".repeat(35)}`,
  created_at: "2026-12-24T10:00:00Z",
  last_used_at: null,
  expires_at: "2027-03-24T10:00:00Z",
};

const PLACE: HomeView["offers"][number] = {
  id: "r1",
  name: "Spice Corner 12",
  city: "Pune",
  cuisine: "South Indian",
  summary: "South Indian restaurant in Pune",
  open_hours: "10:00-23:00",
  is_open: true,
  rating: 4.6,
  distance_km: 3.2,
  travel_minutes: 8,
  offer: { code: "TWIGGY012", title: "₹40 off", min_total: 249 },
};
const RESTAURANT: Menu["restaurant"] = { ...PLACE, your_rating: null };

const OPTIONS: ProfileOptions = {
  diets: ["veg", "eggetarian", "jain", "nonveg"],
  allergens: ["dairy", "egg", "fish", "gluten", "peanut", "shellfish", "soy", "tree_nut"],
  localities: {
    Bengaluru: ["City centre", "Indiranagar"],
    Pune: ["City centre", "Kothrud", "Viman Nagar"],
  },
};

export const HOME: HomeView = {
  day_part: "morning",
  greeting: "Good morning.",
  weather: {
    text: "24°C and clear in Pune",
    source: "Weather data by Open-Meteo.com",
    source_url: "https://open-meteo.com/",
  },
  suggestion: { label: "Idli sambar for breakfast", message: "Idli sambar for breakfast" },
  usual: null,
  to_rate: null,
  order_again: [],
  chips: [
    { label: "Under ₹299", filters: { max_price: 299 } },
    { label: "25 min or less", filters: { max_eta_minutes: 25 } },
    { label: "Rated 4.5 or higher", filters: { min_rating: 4.5 } },
    { label: "Low spice", filters: { max_spice: 1 } },
  ],
  cuisines: "Biryani,Chinese,Desserts,Healthy,North Indian,Seafood,South Indian,Street Food"
    .split(",")
    .map((name) => ({ label: name, filters: { cuisine: name }, restaurant_count: 3 })),
  offers: [
    PLACE,
    {
      ...PLACE,
      id: "r2",
      name: "Wok House 3",
      cuisine: "Chinese",
      offer: { code: "TWIGGY003", title: "20% off up to ₹80", min_total: 299 },
    },
  ],
};

/** For somebody who has ordered the same thing before. */
export const HOME_WITH_USUAL: HomeView = {
  ...HOME,
  usual: { label: "Your usual from Spice Corner 12", message: "My usual" },
};

function dish(id: string, name: string, changes: Partial<Dish> = {}): Dish {
  return {
    id,
    name,
    price: 120,
    rating: 4.4,
    your_vote: null,
    spice_level: 1,
    veg_type: "veg",
    jain_friendly: true,
    allergens: [],
    prep_minutes: 15,
    eta_minutes: 28,
    orderable: true,
    blocked_reasons: [],
    ...changes,
  };
}

const NOT_VEG = "Not a vegetarian dish, and the user is Jain.";
const DISHES = [
  dish("d1", "Idli Sambar", { allergens: ["dairy", "tree_nut"] }),
  dish("d2", "Idli Sambar (Large)", { price: 170 }),
  dish("d3", "Masala Dosa", { spice_level: 2, eta_minutes: 33 }),
  dish("d4", "Chicken 65", {
    veg_type: "nonveg",
    orderable: false,
    blocked_reasons: [{ code: "DIET_CONFLICT", message: NOT_VEG }],
  }),
];
const RULES: Menu["constraints_applied"] = {
  city: "Pune",
  diet: "jain",
  allergens: ["peanut", "tree_nut"],
  unverified_allergens: ["sesame"],
  budget: 1500,
};

export const MENU: Menu = {
  restaurant: RESTAURANT,
  dishes: DISHES,
  constraints_applied: RULES,
  warnings: [],
};
const IDLI_SAMBAR = { dish_id: "d1", name: "Idli Sambar", quantity: 2, line_total: 240 };

/** What the host sees. A friend has joined and has not chosen yet. */
export const HOSTED: Group = {
  id: "g1",
  restaurant: { id: "r1", name: "Spice Corner 12", cuisine: "South Indian", city: "Pune" },
  host_name: "Asha",
  is_host: true,
  status: "open",
  rules_text: "Jain, no peanut, no tree nut, no sesame",
  warnings: [],
  members: [
    { name: "Asha", is_you: true, is_host: true, items: [IDLI_SAMBAR], total: 240 },
    { name: "Ravi", is_you: false, is_host: false, items: [], total: 0 },
  ],
  total: 240,
  expires_at: "2026-12-26T15:00:00Z",
  code: "example-code-0000000000",
};
/** The same group, as the friend sees it. */
export const JOINED: Group = {
  ...HOSTED,
  is_host: false,
  code: null,
  members: HOSTED.members.map((person) => ({ ...person, is_you: !person.is_you })),
};
export const GROUP_MENU: GroupMenu = {
  dishes: DISHES.map((dish) => ({
    ...dish,
    eta_minutes: null,
    blocked_reasons: dish.orderable
      ? []
      : [
          {
            code: "GROUP_RULES",
            message: `Does not fit the food rules of this group order: ${HOSTED.rules_text}.`,
          },
        ],
  })),
};

/** One event of the stream of a group order. Then the connection ends. */
export function groupEvent(group: Group): Reply {
  const body = `event: group.updated\ndata: ${JSON.stringify({ group })}\n\n`;
  return { body, headers: { "Content-Type": "text/event-stream" } };
}

/** For somebody who has rated this restaurant and two of its dishes. */
export const RATED_MENU: Menu = {
  ...MENU,
  restaurant: { ...RESTAURANT, your_rating: 4.5 },
  dishes: DISHES.map((dish) => ({
    ...dish,
    your_vote: dish.id === "d1" ? "up" : dish.id === "d3" ? "down" : null,
  })),
};
const FOUND = {
  ...RESTAURANT,
  eta_minutes: 28,
  matching_dishes: DISHES.slice(0, 3),
  matching_dish_count: 9,
};
export const PLACES: SearchResult = {
  restaurants: [
    FOUND,
    {
      ...FOUND,
      id: "r2",
      name: "Wok House 3",
      cuisine: "Chinese",
      matching_dish_count: 3,
      offer: null,
    },
    { ...FOUND, id: "r3", name: "Late Bites 8", is_open: false, eta_minutes: null },
  ],
  total_restaurants: 3,
  constraints_applied: RULES,
  warnings: [],
};
export const NO_PLACES: SearchResult = {
  ...PLACES,
  restaurants: [],
  total_restaurants: 0,
  no_match_reason: "Nothing in Pune matches this.",
};
export const BLOCKED_ONLY: SearchResult = {
  ...NO_PLACES,
  blocked_matches: { count: 60, examples: ["Butter Chicken", "Chicken 65"], reasons: [NOT_VEG] },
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
/** An offer that would work for this cart, and the same cart with it. */
export const OFFER = CART.available_offers[0]!;
export const CART_WITH_OFFER: Cart = {
  ...CART,
  offer: OFFER,
  available_offers: [],
  discount: OFFER.discount,
  total: CART.total - OFFER.discount,
};
export const EMPTY_CART: Cart = {
  ...CART,
  restaurant: null,
  items: [],
  available_offers: [],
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
export function today<T>(value: T): T {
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

/** One event of the stream of an order. Then the connection ends. */
export function orderEvent(order: Order): Reply {
  const body = `event: order.updated\ndata: ${JSON.stringify({ order })}\n\n`;
  return { body, headers: { "Content-Type": "text/event-stream" } };
}

/** The order of the recording, placed this many seconds ago. */
export function placedAgo(seconds: number, changes: Partial<Order> = {}): Order {
  const text = JSON.stringify(today(orderOf("placed"))).replace(
    /\d{4}-\d\d-\d\dT[\d:.]+Z/g,
    (time) => new Date(Date.parse(time) - seconds * 1000).toISOString(),
  );
  return { ...(JSON.parse(text) as Order), ...changes };
}

/** An order that arrived yesterday, with a second dish. */
export function delivered(changes: Partial<Order> = {}): Order {
  const order = placedAgo(90_000, { status: "DELIVERED", minutes_remaining: 0 });
  const second = { ...order.items[0]!, dish_id: "d_second", name: "Filter Coffee", quantity: 1 };
  const items = [order.items[0]!, second];
  return { ...order, items, can_cancel: false, can_rate: true, ...changes };
}

/** For somebody whose last order has arrived. The one before was from another restaurant. */
export function homeAfterOrders(): HomeView {
  const last = delivered({ id: "ord_1" });
  const { items, restaurant } = last;
  const before = { ...restaurant, id: "r2", name: "Wok House 3" };
  return {
    ...HOME,
    to_rate: last,
    order_again: [last, delivered({ id: "ord_2", restaurant: before, items: [items[1]!] })],
  };
}

export function cancelled(order: Order): Order {
  const at = new Date().toISOString();
  return {
    ...order,
    status: "CANCELLED",
    minutes_remaining: null,
    can_cancel: false,
    timeline: [order.timeline[0]!, { status: "CANCELLED", at }],
  };
}

/** The preview of the recording, for another cart. */
export function previewFor(cart: Cart, name: "preview" | "warning" = "preview"): ChatEvent[] {
  return eventsOf(name).map((event) => {
    if (event.event === "cart.updated") return { ...event, data: { cart } };
    if (event.event !== "preview") return event;
    const { preview } = event.data;
    return { ...event, data: { preview: { ...preview, cart, total: cart.total } } };
  });
}

/** A whole answer of Genie at once. */
export function answer(turn: TurnName | ChatEvent[]): Reply {
  const events = typeof turn === "string" ? eventsOf(turn) : turn;
  return { body: sse(events), headers: { "Content-Type": "text/event-stream" } };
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
type Handler = Reply | ((request: Request) => Reply | Promise<Reply>);

export function problem(status: number, code: string, message: string, hint = ""): Reply {
  return { status, body: { code, message, hint } };
}

export const SIGNED_OUT = problem(401, "NOT_AUTHENTICATED", "You are not logged in.");

/** The session ends at the first call to this route, and from then on for every question. */
export function sessionEndsAt(name: string): Record<string, Handler> {
  let isOver = false;
  return {
    "GET /api/me": () => (isOver ? SIGNED_OUT : { body: ACCOUNT }),
    [name]: () => {
      isOver = true;
      return SIGNED_OUT;
    },
  };
}

/** Answers every call to the API. Returns the calls, such as "POST /api/auth/login". */
export async function playApi(page: Page, changes: Record<string, Handler> = {}) {
  const calls: { name: string; body: unknown }[] = [];
  /** Like the real API, it only answers someone who is signed in. */
  const signedIn = (reply: Reply) => () =>
    handlers["GET /api/me"] === SIGNED_OUT ? SIGNED_OUT : reply;
  const handlers: Record<string, Handler> = {
    "GET /api/me": SIGNED_OUT,
    "GET /api/profile/options": { body: OPTIONS },
    "GET /api/cart": { body: EMPTY_CART },
    "GET /api/home": { body: HOME },
    "GET /api/addresses": signedIn({ body: [HOUSE, OFFICE] }),
    "GET /api/tokens": signedIn({ body: [] }),
    "GET /api/groups": signedIn({ body: [] }),
    ...changes,
  };
  await page.route("**/api/**", async (route) => {
    const request = route.request();
    const name = `${request.method()} ${new URL(request.url()).pathname}`;
    const isSound = request.headers()["content-type"]?.startsWith("audio/");
    calls.push({ name, body: isSound ? request.postDataBuffer() : request.postDataJSON() });
    // The stream of an order stays open, and nothing happens to the order.
    if (!handlers[name] && name.endsWith("/events")) return;
    const handler = handlers[name] ?? problem(404, "NOT_FOUND", `The test does not play ${name}`);
    const reply = typeof handler === "function" ? await handler(request) : handler;
    if (reply.delay) await new Promise((resolve) => setTimeout(resolve, reply.delay));
    await route
      .fulfill({
        status: reply.status ?? 200,
        headers: reply.headers,
        ...(typeof reply.body === "string" || reply.body instanceof Buffer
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
export async function liveStream(page: Page, path = "/api/chat") {
  await page.addInitScript((path) => {
    const realFetch = window.fetch;
    window.fetch = async (input, init) => {
      if (input !== path) return realFetch(input, init);
      const body = new ReadableStream<Uint8Array>({
        start(controller) {
          Object.assign(window, { chatStream: controller });
        },
      });
      return new Response(body, { headers: { "Content-Type": "text/event-stream" } });
    };
  }, path);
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
