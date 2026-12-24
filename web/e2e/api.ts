import type { Page, Request } from "@playwright/test";

import type { Account, ProfileOptions } from "../lib/api.ts";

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
          ? { body: reply.body, contentType: "text/html" }
          : reply.body === undefined
            ? {}
            : { json: reply.body }),
      })
      // The page may be gone before a slow answer is ready.
      .catch(() => {});
  });
  return { calls, handlers };
}

/** What the browser remembers from an earlier login. */
export async function returning(page: Page) {
  await page.addInitScript(() => {
    if (sessionStorage.getItem("prepared")) return;
    sessionStorage.setItem("prepared", "1");
    localStorage.setItem("twiggy-returning", "1");
  });
}
