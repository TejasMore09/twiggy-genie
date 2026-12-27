/** The orders pages: the list, one order that moves on by itself, and cancelling it. */
import { expect, test, type Page } from "@playwright/test";

import type { Order } from "../lib/api.ts";
import {
  ACCOUNT,
  cancelled,
  CHAT_PATH,
  liveStream,
  orderEvent,
  orderOf,
  placedAgo,
  playApi,
  problem,
  returning,
  savedUntil,
  sessionEndsAt,
} from "./api.ts";

const ID = "ord_1";
const EVENTS = `GET /api/orders/${ID}/events`;
type Changes = Parameters<typeof playApi>[1];

async function openOrder(page: Page, order: Order, changes: Changes = {}) {
  await returning(page);
  const api = await playApi(page, {
    "GET /api/me": { body: ACCOUNT },
    [`GET /api/orders/${ID}`]: { body: order },
    ...changes,
  });
  await page.goto(`/orders/${ID}`);
  return api;
}

const placed = (seconds = 0) => placedAgo(seconds, { id: ID });
const status = (page: Page) => page.getByRole("region", { name: "Order status" });
const title = (page: Page, name: string) => status(page).getByRole("heading", { name });
const count = (calls: { name: string }[], name: string) =>
  calls.filter((call) => call.name === name).length;

test("an order moves from placed to delivered without a reload", async ({ page }) => {
  await page.clock.install();
  const { calls } = await openOrder(page, placed());
  await expect(title(page, "Placed")).toBeVisible();
  // Real seconds until each step: 20, 80, 100 and 330.
  for (const [later, name] of [
    ["00:21", "Accepted"],
    ["01:00", "Being prepared"],
    ["00:20", "On its way"],
    ["03:50", "Delivered"],
  ] as const) {
    await page.clock.runFor(later);
    await expect(title(page, name)).toBeVisible();
    await expect(status(page).locator("[aria-current=step]")).toContainText(name);
  }
  await expect(status(page).getByText("min left")).toHaveCount(0);
  await expect(page.getByRole("button", { name: "Cancel order" })).toHaveCount(0);
  expect(count(calls, `GET /api/orders/${ID}`)).toBe(1);
});

test("an order that somebody cancels elsewhere", async ({ page }) => {
  let tell: (order: Order) => void = () => {};
  const told = new Promise<Order>((resolve) => (tell = resolve));
  const order = placed();
  const { calls } = await openOrder(page, order, { [EVENTS]: async () => orderEvent(await told) });
  await expect(page.getByRole("button", { name: "Cancel order" })).toBeVisible();
  tell(cancelled(order));
  await expect(title(page, "Cancelled")).toBeVisible();
  await expect(page.getByRole("button", { name: "Cancel order" })).toHaveCount(0);
  await expect(status(page).getByRole("listitem")).toHaveCount(2);
  // It is over, so nobody listens any more.
  await page.waitForTimeout(1500);
  expect(count(calls, EVENTS)).toBe(1);
});

test("a longer break is mentioned, and comes to an end", async ({ page }) => {
  let isDown = true;
  const order = placed();
  const { calls } = await openOrder(page, order, {
    [EVENTS]: () => (isDown ? problem(502, "INTERNAL", "Oops.") : new Promise(() => {})),
  });
  await expect(page.getByText("Live updates are paused.")).toBeVisible();
  // The order still moves on by the clock.
  await expect(title(page, "Placed")).toBeVisible();
  isDown = false;
  await expect.poll(() => count(calls, EVENTS)).toBeGreaterThan(1);
});

test("after a break, the notice is gone", async ({ page }) => {
  const live = await liveStream(page, `/api/orders/${ID}/events`);
  const order = placed();
  await openOrder(page, order);
  await expect(title(page, "Placed")).toBeVisible();
  await live.breakOff();
  // A short break is nobody's business.
  await page.waitForTimeout(1500);
  await expect(page.getByText("Live updates are paused.")).toHaveCount(0);
  await expect(page.getByText("Live updates are paused.")).toBeVisible();
  // As soon as the page has connected again.
  await expect(() => live.send([{ event: "order.updated", data: { order } }])).toPass();
  await expect(page.getByText("Live updates are paused.")).toHaveCount(0);
  await expect(title(page, "Placed")).toBeVisible();
});

test("cancelling asks once more, and sends one request", async ({ page }) => {
  const order = placed();
  const cancel = `POST /api/orders/${ID}/cancel`;
  const { calls } = await openOrder(page, order, {
    [cancel]: { body: cancelled(order), delay: 200 },
  });
  await page.getByRole("button", { name: "Cancel order" }).click();
  // The harmless answer has the focus.
  await expect(page.getByRole("button", { name: "Keep my order" })).toBeFocused();
  await page.keyboard.press("Enter");
  await expect(page.getByRole("button", { name: "Cancel order" })).toBeFocused();
  expect(count(calls, cancel)).toBe(0);

  await page.keyboard.press("Enter");
  await page.getByRole("button", { name: "Yes, cancel it" }).dblclick();
  await expect(title(page, "Cancelled")).toBeVisible();
  expect(count(calls, cancel)).toBe(1);
});

test("after cancelling with the keyboard, the new status has the focus", async ({ page }) => {
  const order = placed();
  await openOrder(page, order, {
    [`POST /api/orders/${ID}/cancel`]: { body: cancelled(order) },
  });
  await page.getByRole("button", { name: "Cancel order" }).press("Enter");
  await expect(page.getByRole("button", { name: "Keep my order" })).toBeFocused();
  await page.keyboard.press("Tab");
  await page.keyboard.press("Enter");
  await expect(title(page, "Cancelled")).toBeVisible();
  await expect(status(page)).toBeFocused();
});

test("the kitchen was faster", async ({ page }) => {
  await openOrder(page, placed(), {
    [`POST /api/orders/${ID}/cancel`]: problem(
      409,
      "CANNOT_CANCEL",
      "The order is already PREPARING.",
      "Call track_order to see when it arrives.",
    ),
  });
  await page.getByRole("button", { name: "Cancel order" }).click();
  await page.getByRole("button", { name: "Yes, cancel it" }).click();
  await expect(status(page).getByRole("alert")).toHaveText(
    "The kitchen has just started, so it is too late.",
  );
});

test("the time to cancel runs out", async ({ page }) => {
  await page.clock.install();
  await openOrder(page, placed(70));
  await expect(page.getByText(/Time left: 0:(10|0[1-9])/)).toBeVisible();
  await page.clock.runFor("00:11");
  await expect(page.getByText("can no longer be cancelled")).toBeVisible();
  await expect(page.getByRole("button", { name: "Cancel order" })).toHaveCount(0);
});

test("the session has ended while an order is open", async ({ page }) => {
  await openOrder(page, placed(), sessionEndsAt(EVENTS));
  await expect(page).toHaveURL(`/login?next=${encodeURIComponent(`/orders/${ID}`)}`);
});

test("the list: active orders first, then older ones on request", async ({ page }) => {
  await returning(page);
  const old = Array.from({ length: 3 }, (_, i) => placedAgo(90_000 + i, { id: `ord_old${i}` }));
  const { calls } = await playApi(page, {
    "GET /api/me": { body: ACCOUNT },
    "GET /api/orders": (request) =>
      new URL(request.url()).searchParams.get("before") === "ord_old1"
        ? { body: { orders: [old[2]], next_before: null } }
        : { body: { orders: [old[0], placed(5), old[1]], next_before: "ord_old1" } },
    [`GET /api/orders/${ID}`]: { body: placed(5) },
  });
  await page.goto("/");
  await page.getByRole("link", { name: "Orders" }).click();
  await expect(
    page.getByRole("region", { name: "On the way to you" }).getByRole("listitem"),
  ).toHaveCount(1);
  const earlier = page.getByRole("region", { name: "Earlier" });
  await expect(earlier.getByRole("listitem")).toHaveCount(2);
  await page.getByRole("button", { name: "Show older orders" }).click();
  await expect(earlier.getByRole("listitem")).toHaveCount(3);
  await expect(page.getByRole("button", { name: "Show older orders" })).toHaveCount(0);
  expect(count(calls, "GET /api/orders")).toBe(2);

  await page.getByRole("region", { name: "On the way to you" }).getByRole("link").click();
  await expect(page).toHaveURL(`/orders/${ID}`);
  await expect(title(page, "Placed")).toBeVisible();
  // One order still belongs to the section Orders.
  await expect(page.getByRole("navigation", { name: "Main" }).locator("[aria-current]")).toHaveText(
    "Orders",
  );
  await page.getByRole("link", { name: "All orders" }).click();
  await expect(page).toHaveURL("/orders");
});

test("the list could not be loaded, and a second try works", async ({ page }) => {
  await returning(page);
  const { handlers } = await playApi(page, {
    "GET /api/me": { body: ACCOUNT },
    "GET /api/orders": problem(500, "INTERNAL", "Something went wrong."),
  });
  await page.goto("/orders");
  await expect(page.getByText("Something went wrong.")).toBeVisible();
  handlers["GET /api/orders"] = { body: { orders: [], next_before: null } };
  await page.getByRole("button", { name: "Try again" }).click();
  await expect(page.getByText("not ordered anything")).toBeVisible();
});

test("the card in the chat hears of a cancellation too, and leads to the order", async ({
  page,
}) => {
  await returning(page, { withChat: true });
  const { id } = orderOf("placed");
  let tell: (order: Order) => void = () => {};
  const told = new Promise<Order>((resolve) => (tell = resolve));
  await playApi(page, {
    "GET /api/me": { body: ACCOUNT },
    [`GET ${CHAT_PATH}`]: savedUntil("placed"),
    [`GET /api/orders/${id}/events`]: async () => orderEvent(await told),
  });
  await page.goto("/");
  await expect(title(page, "Placed")).toBeVisible();
  await expect(page.getByRole("link", { name: "Order details" })).toHaveAttribute(
    "href",
    `/orders/${id}`,
  );
  tell(cancelled(placedAgo(5)));
  await expect(title(page, "Cancelled")).toBeVisible();
});
