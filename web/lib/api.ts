import type { components } from "./api-types.ts";

type Schemas = components["schemas"];
export type Account = Schemas["Account"];
export type Allergen = Schemas["Allergen"];
export type City = Schemas["City"];
export type Diet = Schemas["Diet"];
export type LoginInput = Schemas["LoginInput"];
export type ProfileOptions = Schemas["ProfileOptions"];
export type SignUpInput = Schemas["SignUpInput"];

/** Every failed request ends up here, with a message that can be shown as it is. */
export class ApiError extends Error {
  readonly code: string;
  /** For RATE_LIMITED: how long to wait. Otherwise 0. */
  readonly retryAfterSeconds: number;

  constructor(code: string, message: string, retryAfterSeconds = 0) {
    super(message);
    this.code = code;
    this.retryAfterSeconds = retryAfterSeconds;
  }
}

type Method = "GET" | "POST" | "PUT" | "DELETE";

/** Calls our API. next.config.ts passes /api on to the backend, so the cookie is first-party. */
export async function request<T = void>(method: Method, path: string, body?: unknown): Promise<T> {
  let response: Response;
  try {
    response = await fetch(path, {
      method,
      cache: "no-store",
      ...(body !== undefined && {
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(body),
      }),
    });
  } catch {
    throw new ApiError(
      "OFFLINE",
      "We can't reach Twiggy. Check your connection and try again.",
    );
  }
  if (response.status === 204) return undefined as T;
  // A proxy in between can answer with a web page, for example while the server starts.
  const reply = await response.json().catch(() => null);
  if (response.ok && reply !== null) return reply as T;
  if (typeof reply?.code !== "string" || typeof reply.message !== "string") {
    throw new ApiError("NO_ANSWER", "Twiggy is not answering right now. Try again in a moment.");
  }
  throw new ApiError(
    reply.code,
    [reply.message, reply.hint].filter(Boolean).join(" "),
    Number(response.headers.get("Retry-After")) || 0,
  );
}
