import type { components } from "./api-types.ts";
import { noteServerTime } from "./clock.ts";

type Schemas = components["schemas"];
export type AccessKey = Schemas["TokenView"];
export type Account = Schemas["Account"];
export type ReplyLanguage = Schemas["ReplyLanguage"];
export type Address = Schemas["AddressView"];
export type AddressInput = Schemas["AddressInput"];
export type Allergen = Schemas["Allergen"];
export type Cart = Schemas["CartView"];
export type CartChange = Schemas["CartChange"];
export type CartLine = Schemas["CartLine"];
export type City = Schemas["City"];
export type Conversation = Schemas["Conversation"];
export type Cuisine = Schemas["CuisineView"];
export type Diet = Schemas["Diet"];
export type Dish = Schemas["DishView"];
export type FilterValues = Schemas["FilterValues"];
export type FoundRestaurant = Schemas["FoundRestaurant"];
export type ClosedGroup = Schemas["ClosedGroup"];
export type Group = Schemas["GroupView"];
export type GroupMenu = Schemas["GroupMenu"];
export type GroupRules = Schemas["GroupRules"];
export type GroupSummary = Schemas["GroupSummary"];
export type HomeView = Schemas["HomeView"];
export type LoginInput = Schemas["LoginInput"];
export type Menu = Schemas["MenuResult"];
export type NewAccessKey = Schemas["NewToken"];
export type Notice = Schemas["Notice"];
export type Order = Schemas["OrderView"];
export type OrderPage = Schemas["OrderPage"];
export type Rating = Schemas["RatingView"];
export type RatingInput = Schemas["RatingInput"];
export type Reorder = Schemas["ReorderView"];
export type Offer = Schemas["OfferView"];
export type OrderStatus = Schemas["OrderStatus"];
export type PaymentMethod = Schemas["PaymentMethod"];
export type Profile = Schemas["AccountProfile"];
export type ProfileChange = Schemas["ProfileChange"];
export type ProfileOptions = Schemas["ProfileOptions"];
export type SearchResult = Schemas["SearchResult"];
export type SignUpInput = Schemas["SignUpInput"];
export type Sort = Schemas["BrowseSort"];
export type Transcript = Schemas["Transcript"];
export type Vote = Schemas["Vote"];
export type VegType = Schemas["VegType"];

/** Every failed request ends up here, with a message that can be shown as it is. */
export class ApiError extends Error {
  readonly code: string;
  /** Only what went wrong. The hints of the cart are written for assistants, not for people. */
  readonly reason: string;
  /** For RATE_LIMITED: how long to wait. Otherwise 0. */
  readonly retryAfterSeconds: number;
  /** Twiggy itself has not answered, for example because the free server is still waking up. */
  readonly isUnreachable: boolean;

  constructor(
    code: string,
    reason: string,
    hint = "",
    retryAfterSeconds = 0,
    isUnreachable = false,
  ) {
    super([reason, hint].filter(Boolean).join(" "));
    this.code = code;
    this.reason = reason;
    this.retryAfterSeconds = retryAfterSeconds;
    this.isUnreachable = isUnreachable;
  }
}

type Method = "GET" | "POST" | "PUT" | "DELETE";

/** The server wakes up in about a minute, and an iPhone gives up on a single request after one. */
const PATIENCE_MS = 100_000;
const LONGEST_PAUSE_MS = 8000;
/** It falls asleep after 15 minutes without a request. */
const MAYBE_ASLEEP_AFTER_MS = 10 * 60_000;
// When the server last answered. Until the first answer, nobody knows if it is awake.
let answeredAt = -Infinity;
let waking: Promise<unknown> | null = null;

/**
 * Calls our API. next.config.ts passes /api on to the backend, so the cookie is first-party.
 * Reading is repeated until the server is there. Anything else is sent once and never again,
 * because nobody can tell whether the first one arrived.
 */
export function request<T = void>(method: Method, path: string, body?: unknown): Promise<T> {
  if (method !== "GET") return ask(method, path, body);
  return patiently(() => ask(method, path));
}

async function patiently<T>(attempt: () => Promise<T>): Promise<T> {
  let end = Date.now() + PATIENCE_MS;
  for (let pause = 1000; ; pause = Math.min(pause * 2, LONGEST_PAUSE_MS)) {
    try {
      return await attempt();
    } catch (error) {
      if (!(error instanceof ApiError) || !error.isUnreachable) throw error;
      // Without a network it is not the server's fault, and there is a notice about it.
      if (isOffline()) end = Date.now() + PATIENCE_MS;
      if (Date.now() + pause > end) throw error;
    }
    await untilOnlineOr(pause);
  }
}

function isOffline(): boolean {
  return globalThis.navigator?.onLine === false;
}

function untilOnlineOr(ms: number): Promise<void> {
  return new Promise((resolve) => {
    const go = () => {
      clearTimeout(timer);
      globalThis.removeEventListener?.("online", go);
      resolve();
    };
    const timer = setTimeout(go, ms);
    globalThis.addEventListener?.("online", go);
  });
}

/** So that something that must not be sent twice does not get lost while the server wakes up. */
async function untilAwake(): Promise<void> {
  if (Date.now() - answeredAt < MAYBE_ASLEEP_AFTER_MS) return;
  waking ??= request("GET", "/healthz").finally(() => (waking = null));
  await waking;
}

async function ask<T>(method: Method, path: string, body?: unknown): Promise<T> {
  const response = await send(method, path, body);
  if (response.status === 204) return undefined as T;
  const reply = await response.json().catch(() => null);
  if (reply === null) throw noAnswer(true);
  return reply as T;
}

/** For Genie's voice. */
export async function requestSound(
  path: string,
  body: unknown,
  signal: AbortSignal,
): Promise<ArrayBuffer> {
  return (await send("POST", path, body, signal)).arrayBuffer();
}

/** For the chat and for tracking: the answer arrives piece by piece. See lib/sse.ts. */
export async function openStream(
  path: string,
  body?: unknown,
  signal?: AbortSignal,
): Promise<ReadableStream<Uint8Array>> {
  const response = await send(body === undefined ? "GET" : "POST", path, body, signal);
  const isStream = response.headers.get("Content-Type")?.startsWith("text/event-stream");
  if (!isStream || !response.body) throw noAnswer(true);
  return response.body;
}

async function send(
  method: Method,
  path: string,
  body?: unknown,
  signal?: AbortSignal,
): Promise<Response> {
  if (method !== "GET") await untilAwake();
  let response: Response;
  try {
    response = await fetch(path, {
      method,
      cache: "no-store",
      signal,
      // A recording names its own format.
      ...(body instanceof Blob
        ? { headers: { "Content-Type": body.type }, body }
        : body !== undefined && {
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify(body),
          }),
    });
  } catch {
    const text = isOffline() ? "You are offline. Try again when the connection is back." : ASLEEP;
    throw new ApiError("OFFLINE", text, "", 0, true);
  }
  noteServerTime(response.headers.get("Date"));
  if (response.ok) {
    // A proxy can also say that everything is fine, and then send a page of its own.
    if (!response.headers.get("Content-Type")?.startsWith("text/html")) answeredAt = Date.now();
    return response;
  }
  // A proxy in between can answer with a web page, for example while the server starts.
  const reply = await response.json().catch(() => null);
  if (typeof reply?.code !== "string" || typeof reply.message !== "string") {
    throw noAnswer(response.status >= 500);
  }
  answeredAt = Date.now();
  const wait = Number(response.headers.get("Retry-After")) || 0;
  throw new ApiError(reply.code, reply.message, reply.hint, wait);
}

const ASLEEP = "Twiggy is not answering right now. Try again in a moment.";

function noAnswer(isUnreachable: boolean): ApiError {
  return new ApiError("NO_ANSWER", ASLEEP, "", 0, isUnreachable);
}
