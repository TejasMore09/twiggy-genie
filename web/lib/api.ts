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

  constructor(code: string, reason: string, hint = "", retryAfterSeconds = 0) {
    super([reason, hint].filter(Boolean).join(" "));
    this.code = code;
    this.reason = reason;
    this.retryAfterSeconds = retryAfterSeconds;
  }
}

type Method = "GET" | "POST" | "PUT" | "DELETE";

/** Calls our API. next.config.ts passes /api on to the backend, so the cookie is first-party. */
export async function request<T = void>(method: Method, path: string, body?: unknown): Promise<T> {
  const response = await send(method, path, body);
  if (response.status === 204) return undefined as T;
  const reply = await response.json().catch(() => null);
  if (reply === null) throw noAnswer();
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
  if (!isStream || !response.body) throw noAnswer();
  return response.body;
}

async function send(
  method: Method,
  path: string,
  body?: unknown,
  signal?: AbortSignal,
): Promise<Response> {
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
    throw new ApiError("OFFLINE", "We can't reach Twiggy. Check your connection and try again.");
  }
  noteServerTime(response.headers.get("Date"));
  if (response.ok) return response;
  // A proxy in between can answer with a web page, for example while the server starts.
  const reply = await response.json().catch(() => null);
  if (typeof reply?.code !== "string" || typeof reply.message !== "string") throw noAnswer();
  const wait = Number(response.headers.get("Retry-After")) || 0;
  throw new ApiError(reply.code, reply.message, reply.hint, wait);
}

function noAnswer(): ApiError {
  return new ApiError("NO_ANSWER", "Twiggy is not answering right now. Try again in a moment.");
}
