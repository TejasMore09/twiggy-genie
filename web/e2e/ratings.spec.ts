/** Rating an order that has arrived, ordering it again, and what the user sees of it later. */
import { expect, test, type Page } from "@playwright/test";

import type { Conversation, Order, RatingInput } from "../lib/api.ts";
import type { ChatEvent } from "../lib/chat.ts";
import {
  ACCOUNT,
  answer,
  CART,
  CHAT_PATH,
  delivered,
  EMPTY_CART,
  HOME,
  HOME_WITH_USUAL,
  homeAfterOrders,
  orderEvent,
  orderOf,
  placedAgo,
  playApi,
  problem,
  RATED_MENU,
  returning,
  savedUntil,
  sessionEndsAt,
} from "./api.ts";

const ID = "ord_1";
const RATE = `PUT /api/orders/${ID}/rating`;
const REORDER = `POST /api/orders/${ID}/reorder`;
const ORDER = delivered({ id: ID });
const [FIRST, SECOND] = [ORDER.items[0]!.name, ORDER.items[1]!.name];
type Changes = Parameters<typeof playApi>[1];

/** Saves like the server: the answer is the order with exactly the rating that was sent. */
function saves(order: Order) {
  return (request: { postDataJSON: () => unknown }) => {
    const { stars, dishes = {} } = request.postDataJSON() as RatingInput;
    return { body: { ...order, rating: { stars, dishes } } };
  };
}

async function openOrder(page: Page, order: Order, changes: Changes = {}) {
  await returning(page);
  const api = await playApi(page, {
    "GET /api/me": { body: ACCOUNT },
    [`GET /api/orders/${ID}`]: { body: order },
    [RATE]: saves(order),
    ...changes,
  });
  await page.goto(`/orders/${ID}`);
  return api;
}

const rating = (page: Page) => page.getByRole("region", { name: "Your rating" });
const star = (page: Page, name: string) => page.getByRole("radio", { name, exact: true });
/** The input itself is hidden behind its star. */
const tapStar = (page: Page, name: string) =>
  page.locator("label", { has: star(page, name) }).click();
const sent = (calls: { name: string; body: unknown }[], name: string) =>
  calls.filter((call) => call.name === name).map((call) => call.body);

test("rate an order, then change the rating", async ({ page }) => {
  const { calls } = await openOrder(page, ORDER);
  const save = page.getByRole("button", { name: "Save rating" });
  await expect(rating(page).getByText("How was your order?")).toBeVisible();
  // Without stars there is nothing to save, and in the page itself nothing to skip.
  await expect(save).toHaveCount(0);
  await expect(page.getByRole("button", { name: "Not now" })).toHaveCount(0);

  await tapStar(page, "4 stars");
  const liked = page.getByRole("button", { name: `I liked ${FIRST}`, exact: true });
  const disliked = page.getByRole("button", { name: `I didn’t like ${SECOND}`, exact: true });
  await liked.click();
  await disliked.click();
  await expect(liked).toHaveAttribute("aria-pressed", "true");
  await save.dblclick();
  await expect(rating(page).getByText("You: 4 of 5")).toBeVisible();
  await expect(rating(page).getByText(`You liked ${FIRST}`)).toBeVisible();
  await expect(rating(page).getByText(`You didn’t like ${SECOND}`)).toBeVisible();
  const [one, two] = ORDER.items.map(({ dish_id }) => dish_id) as [string, string];
  expect(sent(calls, RATE)).toEqual([{ stars: 4, dishes: { [one]: "up", [two]: "down" } }]);

  await page.getByRole("button", { name: "Change rating" }).click();
  await expect(star(page, "4 stars")).toBeChecked();
  await tapStar(page, "2 stars");
  // The same thumb once more takes it back, and the other one replaces it.
  await disliked.click();
  await page.getByRole("button", { name: `I didn’t like ${FIRST}`, exact: true }).click();
  await expect(liked).toHaveAttribute("aria-pressed", "false");
  await save.click();
  await expect(rating(page).getByText("You: 2 of 5")).toBeVisible();
  expect(sent(calls, RATE)[1]).toEqual({ stars: 2, dishes: { [one]: "down" } });
});

test("rating with the keyboard keeps the focus", async ({ page }) => {
  await openOrder(page, ORDER);
  await star(page, "1 star").focus();
  await page.keyboard.press("ArrowRight");
  await page.keyboard.press("ArrowRight");
  await expect(star(page, "3 stars")).toBeChecked();
  await page.getByRole("button", { name: "Save rating" }).press("Enter");
  await expect(rating(page).getByText("You: 3 of 5").locator("..")).toBeFocused();
  await page.getByRole("button", { name: "Change rating" }).press("Enter");
  await expect(rating(page).getByRole("group", { name: "How was your order?" })).toBeFocused();
});

test("a rating that could not be saved stays on the screen", async ({ page }) => {
  const { handlers } = await openOrder(page, ORDER, {
    [RATE]: problem(500, "INTERNAL", "Something went wrong."),
  });
  await tapStar(page, "5 stars");
  await page.getByRole("button", { name: "Save rating" }).click();
  await expect(rating(page).getByRole("alert")).toHaveText("Something went wrong.");
  await expect(star(page, "5 stars")).toBeChecked();
  handlers[RATE] = saves(ORDER);
  await page.getByRole("button", { name: "Save rating" }).click();
  await expect(rating(page).getByText("You: 5 of 5")).toBeVisible();
});

test("an order on its way has no rating and nothing to repeat yet", async ({ page }) => {
  let tell: (order: Order) => void = () => {};
  const told = new Promise<Order>((resolve) => (tell = resolve));
  await openOrder(page, placedAgo(120, { id: ID }), {
    [`GET /api/orders/${ID}/events`]: async () => orderEvent(await told),
  });
  await expect(page.getByRole("heading", { name: "On its way" })).toBeVisible();
  await expect(rating(page)).toHaveCount(0);
  await expect(page.getByRole("button", { name: "Order again" })).toHaveCount(0);
  tell(ORDER);
  await expect(rating(page)).toBeVisible();
  await expect(page.getByRole("button", { name: "Order again" })).toBeVisible();
});

test.describe("in the chat", () => {
  const { id } = orderOf("placed");
  const arrived = delivered({ id });
  async function openChat(page: Page, order: Order, arrives = Promise.resolve()) {
    await returning(page, { withChat: true });
    const api = await playApi(page, {
      "GET /api/me": { body: ACCOUNT },
      [`GET ${CHAT_PATH}`]: savedUntil("placed"),
      [`GET /api/orders/${id}/events`]: async () => arrives.then(() => orderEvent(order)),
      [`PUT /api/orders/${id}/rating`]: saves(order),
    });
    await page.goto("/");
    return api;
  }

  test("the card asks when the order has arrived", async ({ page }) => {
    let arrive = () => {};
    const { calls } = await openChat(page, arrived, new Promise((resolve) => (arrive = resolve)));
    await expect(page.getByRole("heading", { name: "Placed" })).toBeVisible();
    await expect(page.getByText("How was your order?")).toHaveCount(0);
    arrive();
    await expect(page.getByText("How was your order?")).toBeVisible();
    await tapStar(page, "5 stars");
    await page.getByRole("button", { name: "Save rating" }).click();
    await expect(page.getByText("Thank you for your rating")).toBeVisible();
    await expect(page.getByText("You: 5 of 5")).toBeVisible();
    expect(sent(calls, `PUT /api/orders/${id}/rating`)).toEqual([{ stars: 5, dishes: {} }]);
  });

  test("nobody has to answer", async ({ page }) => {
    const { calls } = await openChat(page, arrived);
    await page.getByRole("button", { name: "Not now" }).click();
    await expect(page.getByText("You can rate it later")).toBeFocused();
    await expect(page.getByText("How was your order?")).toHaveCount(0);
    expect(sent(calls, `PUT /api/orders/${id}/rating`)).toEqual([]);
  });

  test("an old chat shows the rating that was given since", async ({ page }) => {
    // The status was asked for after the delivery, and the order had no rating then.
    const { body } = savedUntil("placed") as { body: Conversation };
    for (const { trace } of body.messages) {
      const events = (trace?.events ?? []) as ChatEvent[];
      for (const event of events) if (event.event === "order.updated") event.data.order = arrived;
    }
    await returning(page, { withChat: true });
    const rated = { ...arrived, rating: { stars: 4, dishes: {} } };
    const { calls } = await playApi(page, {
      "GET /api/me": { body: ACCOUNT },
      [`GET ${CHAT_PATH}`]: { body },
      [`GET /api/orders/${id}/events`]: orderEvent(rated),
    });
    await page.goto("/");
    await expect(page.getByText("You: 4 of 5")).toBeVisible();
    await page.waitForTimeout(1200);
    // Asked once, because nothing else can happen to it.
    expect(calls.filter(({ name }) => name.endsWith("/events"))).toHaveLength(1);
  });
});

test("order again: all of it is in the cart", async ({ page }) => {
  const { calls } = await openOrder(page, ORDER, {
    [REORDER]: { body: { cart: CART, skipped: [] }, delay: 200 },
  });
  await page.getByRole("button", { name: "Order again" }).dblclick();
  await expect(page.getByText("All dishes are in your cart, at today’s prices.")).toBeVisible();
  expect(sent(calls, REORDER)).toEqual([{ replace_cart: false }]);
  await page.getByRole("link", { name: "Go to checkout" }).click();
  await expect(page).toHaveURL("/checkout");
  await expect(page.getByText(CART.items[0]!.name).first()).toBeVisible();
});

test("order again: what is not allowed today is named", async ({ page }) => {
  const why = { name: SECOND!, reason: "Contains dairy, which the user is allergic to." };
  const { handlers } = await openOrder(page, ORDER, {
    [REORDER]: { body: { cart: CART, skipped: [why] } },
  });
  await page.getByRole("button", { name: "Order again" }).click();
  await expect(page.getByText("The rest is in your cart.")).toBeVisible();
  await expect(page.getByText("Contains dairy, which you are allergic to.")).toBeVisible();
  await expect(page.getByRole("link", { name: "Go to checkout" })).toBeVisible();

  const both = [{ ...why, name: FIRST! }, why];
  handlers[REORDER] = { body: { cart: EMPTY_CART, skipped: both } };
  await page.getByRole("button", { name: "Order again" }).click();
  await expect(page.getByText("None of these dishes fits your food rules today.")).toBeVisible();
  await expect(page.getByRole("link", { name: "Go to checkout" })).toHaveCount(0);
});

test("order again: a cart of another restaurant is given up only on request", async ({ page }) => {
  const { calls } = await openOrder(page, ORDER, {
    "GET /api/cart": { body: CART },
    [REORDER]: (request) =>
      (request.postDataJSON() as { replace_cart: boolean }).replace_cart
        ? { body: { cart: CART, skipped: [] } }
        : problem(409, "CART_RESTAURANT_CONFLICT", "Another restaurant.", "Ask the user."),
  });
  const again = page.getByRole("button", { name: "Order again" });
  await again.click();
  await expect(page.getByText(`Your cart has dishes from ${CART.restaurant!.name}`)).toBeVisible();
  await page.getByRole("button", { name: "Keep my cart" }).click();
  expect(sent(calls, REORDER)).toEqual([{ replace_cart: false }]);
  await again.click();
  await page.getByRole("button", { name: "Start a new cart" }).click();
  await expect(page.getByText("All dishes are in your cart")).toBeVisible();
  expect(sent(calls, REORDER).at(-1)).toEqual({ replace_cart: true });
});

test("order again: the restaurant is closed, or the session is over", async ({ page }) => {
  const { handlers } = await openOrder(page, ORDER, {
    [REORDER]: problem(409, "RESTAURANT_CLOSED", "This restaurant is closed.", "Search again."),
  });
  await page.getByRole("button", { name: "Order again" }).click();
  await expect(page.getByText("This restaurant is closed.")).toBeVisible();
  await expect(page.getByText("Search again.")).toHaveCount(0);
  Object.assign(handlers, sessionEndsAt(REORDER));
  await page.getByRole("button", { name: "Order again" }).click();
  await expect(page).toHaveURL(`/login?next=${encodeURIComponent(`/orders/${ID}`)}`);
});

test("the usual on the home page is one tap", async ({ page }) => {
  await returning(page);
  const { calls } = await playApi(page, {
    "GET /api/me": { body: ACCOUNT },
    "GET /api/cart": { body: CART },
    "GET /api/home": { body: HOME_WITH_USUAL },
    "POST /api/chat": answer("preview"),
  });
  await page.goto("/");
  await page.getByRole("button", { name: "Your usual from Spice Corner 12" }).click();
  await expect(page.getByText("Valid for")).toBeVisible();
  expect(sent(calls, "POST /api/chat")).toEqual([
    expect.objectContaining({ message: "My usual" }),
  ]);
});

test.describe("on the home page", () => {
  const lastOrder = (page: Page) => page.getByRole("region", { name: "Your last order" });
  async function openHome(page: Page, changes: Changes = {}) {
    await returning(page);
    const api = await playApi(page, {
      "GET /api/me": { body: ACCOUNT },
      "GET /api/home": { body: homeAfterOrders() },
      [RATE]: saves(ORDER),
      ...changes,
    });
    await page.goto("/");
    return api;
  }

  test("the last order can be rated", async ({ page }) => {
    const { calls } = await openHome(page);
    await expect(lastOrder(page)).toContainText(FIRST);
    await tapStar(page, "4 stars");
    await page.getByRole("button", { name: "Save rating" }).click();
    await expect(lastOrder(page).getByText("You: 4 of 5")).toBeVisible();
    expect(sent(calls, RATE)).toEqual([{ stars: 4, dishes: {} }]);
  });

  test("“Not now” counts for this order only", async ({ page }) => {
    const { handlers } = await openHome(page);
    await page.getByRole("button", { name: "Not now" }).click();
    await expect(page.getByText("You can rate it later")).toBeFocused();
    await page.reload();
    await expect(page.getByRole("region", { name: "Order again" })).toBeVisible();
    await expect(lastOrder(page)).toHaveCount(0);

    const next = delivered({ id: "ord_3" });
    handlers["GET /api/home"] = { body: { ...homeAfterOrders(), to_rate: next } };
    await page.reload();
    await expect(lastOrder(page).getByText("How was your order?")).toBeVisible();
  });

  test("an old order goes into the cart with one tap", async ({ page }) => {
    const { calls } = await openHome(page, {
      "POST /api/orders/ord_2/reorder": { body: { cart: CART, skipped: [] } },
    });
    const again = page.getByRole("region", { name: "Order again" });
    await expect(again.getByRole("button")).toHaveCount(2);
    // The name says which order it is.
    await again.getByRole("button", { name: `Order again (1 x ${SECOND})`, exact: true }).click();
    await expect(again.getByText("All dishes are in your cart, at today’s prices.")).toBeVisible();
    await expect(again.getByRole("link", { name: "Go to checkout" })).toHaveCount(1);
    expect(sent(calls, "POST /api/orders/ord_2/reorder")).toEqual([{ replace_cart: false }]);
  });

  test("without an old order neither part is there", async ({ page }) => {
    await openHome(page, { "GET /api/home": { body: HOME } });
    await expect(page.getByRole("heading", { name: "Offers near you" })).toBeVisible();
    await expect(page.getByRole("region", { name: "Order again" })).toHaveCount(0);
    await expect(lastOrder(page)).toHaveCount(0);
  });
});

test("the own rating stands next to the public one", async ({ page }) => {
  await returning(page);
  await playApi(page, {
    "GET /api/me": { body: ACCOUNT },
    "GET /api/restaurants/r1/menu": { body: RATED_MENU },
  });
  await page.goto("/explore/r1");
  await expect(page.getByText("4.6 of 5 stars for the restaurant")).toBeVisible();
  await expect(page.getByText("You: 4.5 of 5")).toBeVisible();
  await expect(page.getByText("You liked it")).toHaveCount(1);
  await expect(page.getByText("You didn’t like it")).toHaveCount(1);
});
