/** Ordering with friends: starting, joining with the link, choosing, and closing. */
import { expect, test, type Page } from "@playwright/test";

import type { ClosedGroup, Group } from "../lib/api.ts";
import {
  ACCOUNT,
  CART,
  GROUP_MENU,
  groupEvent,
  HOSTED,
  JOINED,
  MENU,
  playApi,
  problem,
  returning,
  SIGNED_OUT,
} from "./api.ts";

type Changes = Parameters<typeof playApi>[1];
const ITEMS = "PUT /api/groups/g1/items";
const EVENTS = "GET /api/groups/g1/events";

async function open(page: Page, path: string, changes: Changes = {}) {
  await returning(page);
  const api = await playApi(page, { "GET /api/me": { body: ACCOUNT }, ...changes });
  await page.goto(path);
  return api;
}

const openGroup = (page: Page, group: Group, changes: Changes = {}) =>
  open(page, "/group/g1", {
    "GET /api/groups/g1": { body: group },
    "GET /api/groups/g1/menu": { body: GROUP_MENU },
    ...changes,
  });

/** The group after the one who looks at it has chosen this many of a dish. */
function withOwn(group: Group, dish_id: string, name: string, quantity: number): Group {
  const line = { dish_id, name, quantity, line_total: 120 * quantity };
  const members = group.members.map((person) =>
    person.is_you ? { ...person, items: quantity ? [line] : [], total: line.line_total } : person,
  );
  return { ...group, members, total: members.reduce((sum, { total }) => sum + total, 0) };
}

const chosen = (page: Page) => page.getByRole("region", { name: "What everybody has chosen" });
const status = (page: Page) => page.getByRole("region", { name: "Group order status" });
const sent = (calls: { name: string; body: unknown }[], name: string) =>
  calls.filter((call) => call.name === name).map(({ body }) => body);

test("the host reads what friends will see before there is a link", async ({ page }) => {
  const { calls } = await open(page, "/explore/r1", {
    "GET /api/restaurants/r1/menu": { body: MENU },
    "GET /api/groups/rules": { body: { text: HOSTED.rules_text } },
    "POST /api/groups": { body: HOSTED },
    "GET /api/groups/g1": { body: HOSTED },
    "GET /api/groups/g1/menu": { body: GROUP_MENU },
  });
  await page.getByRole("button", { name: "Order with friends" }).click();
  const question = page.getByRole("region", { name: "Order with friends" });
  await expect(question).toBeFocused();
  await expect(question).toContainText("Jain, no peanut, no tree nut, no sesame");
  await expect(question).toContainText("They never see your address");
  // Leaving makes nothing.
  await question.getByRole("button", { name: "Not now" }).click();
  await expect(page.getByRole("button", { name: "Order with friends" })).toBeFocused();
  expect(sent(calls, "POST /api/groups")).toEqual([]);

  await page.getByRole("button", { name: "Order with friends" }).click();
  await page.getByRole("button", { name: "Make the link" }).click();
  await expect(page).toHaveURL("/group/g1");
  expect(sent(calls, "POST /api/groups")).toEqual([{ restaurant_id: "r1" }]);
  const { origin } = new URL(page.url());
  const invite = page.getByRole("region", { name: "Invite friends" });
  await expect(invite).toContainText(`${origin}/join/${HOSTED.code}`);
});

test("a host who already has an open group is led to it", async ({ page }) => {
  await open(page, "/explore/r1", {
    "GET /api/restaurants/r1/menu": { body: MENU },
    "GET /api/groups/rules": { body: { text: "Jain" } },
    "POST /api/groups": problem(409, "GROUP_ALREADY_OPEN", "You already have one at Wok House 3."),
  });
  await page.getByRole("button", { name: "Order with friends" }).click();
  await page.getByRole("button", { name: "Make the link" }).click();
  await expect(page.getByRole("alert").getByText("Wok House 3")).toBeVisible();
  await expect(page.getByRole("link", { name: "See your group orders" })).toBeVisible();
});

test("a closed restaurant and one in another city offer no group", async ({ page }) => {
  for (const change of [{ is_open: false }, { travel_minutes: null }]) {
    const menu = { ...MENU, restaurant: { ...MENU.restaurant, ...change } };
    await page.unrouteAll();
    await open(page, "/explore/r1", { "GET /api/restaurants/r1/menu": { body: menu } });
    await expect(page.getByRole("heading", { name: "Spice Corner 12" })).toBeVisible();
    await expect(page.getByRole("button", { name: "Order with friends" })).toHaveCount(0);
  }
});

test("the link leads through the login and back, and joins only after a yes", async ({ page }) => {
  let isSignedIn = false;
  const { calls } = await playApi(page, {
    "GET /api/me": () => (isSignedIn ? { body: ACCOUNT } : SIGNED_OUT),
    "POST /api/auth/login": () => {
      isSignedIn = true;
      return { body: ACCOUNT };
    },
    "POST /api/groups/join": { body: JOINED },
    "GET /api/groups/g1": { body: JOINED },
    "GET /api/groups/g1/menu": { body: GROUP_MENU },
  });
  await page.goto("/join/example-code");
  await expect(page).toHaveURL("/login?next=%2Fjoin%2Fexample-code");
  await expect(page.getByText("A friend invites you to order together.")).toBeVisible();
  await page.getByRole("link", { name: "Create an account" }).click();
  await expect(page).toHaveURL("/signup?next=%2Fjoin%2Fexample-code");
  await expect(page.getByText("A friend invites you to order together.")).toBeVisible();
  await page.goBack();
  await expect(page).toHaveURL("/login?next=%2Fjoin%2Fexample-code");
  await page.getByLabel("Email").fill("asha@example.com");
  await page.getByLabel("Password", { exact: true }).fill("not a real one");
  await page.getByRole("button", { name: "Log in", exact: true }).click();
  await expect(page).toHaveURL("/join/example-code");
  await expect(page.getByText("The others will see your first name")).toBeVisible();
  expect(sent(calls, "POST /api/groups/join")).toEqual([]);
  await page.getByRole("button", { name: "Join the group order" }).click();
  await expect(page).toHaveURL("/group/g1");
  expect(sent(calls, "POST /api/groups/join")).toEqual([{ code: "example-code" }]);
  await expect(status(page)).toContainText("Asha invited you");
});

test("a link that is over, and a full group", async ({ page }) => {
  for (const [code, message, http] of [
    ["NOT_FOUND", "This link does not work. The group order may be over.", 404],
    ["GROUP_FULL", "This group order is full.", 409],
  ] as const) {
    await page.unrouteAll();
    await open(page, "/join/example-code", {
      "POST /api/groups/join": problem(http, code, message),
    });
    await page.getByRole("button", { name: "Join the group order" }).click();
    await expect(page.getByText(message)).toBeVisible();
    // Trying again would not help.
    await expect(page.getByRole("button", { name: "Join the group order" })).toHaveCount(0);
  }
});

test("a friend chooses, and has none of the host's buttons", async ({ page }) => {
  const { calls } = await openGroup(page, JOINED, {
    [ITEMS]: (request) => {
      const { quantity } = request.postDataJSON() as { quantity: number };
      return { body: withOwn(JOINED, "d3", "Masala Dosa", quantity) };
    },
  });
  await page.getByRole("button", { name: "Add Masala Dosa" }).click();
  const counter = page.getByRole("group", { name: "How many Masala Dosa" });
  await expect(counter).toContainText("1");
  await expect(chosen(page)).toContainText("1 x Masala Dosa");
  await counter.getByRole("button", { name: "One more" }).click();
  await expect(chosen(page)).toContainText("2 x Masala Dosa");
  await expect(chosen(page)).toContainText("₹480");
  await counter.getByRole("button", { name: "One less" }).click();
  await counter.getByRole("button", { name: "Remove Masala Dosa" }).click();
  await expect(chosen(page)).not.toContainText("Masala Dosa");
  await expect(page.getByRole("button", { name: "Add Masala Dosa" })).toBeVisible();
  expect(sent(calls, ITEMS)).toEqual(
    [1, 2, 1, 0].map((quantity) => ({ dish_id: "d3", quantity })),
  );
  // Nothing went into the friend's own cart.
  expect(calls.filter(({ name }) => name.startsWith("POST"))).toEqual([]);

  await expect(page.getByRole("region", { name: "Invite friends" })).toHaveCount(0);
  await expect(page.getByRole("button", { name: "Put everything in my cart" })).toHaveCount(0);
  await expect(page.getByRole("button", { name: /^Cancel/ })).toHaveCount(0);
});

test("fast taps are saved one after another, and the last one counts", async ({ page }) => {
  const { calls } = await openGroup(page, JOINED, {
    [ITEMS]: (request) => {
      const { quantity } = request.postDataJSON() as { quantity: number };
      return { body: withOwn(JOINED, "d3", "Masala Dosa", quantity), delay: 600 };
    },
  });
  await page.getByRole("button", { name: "Add Masala Dosa" }).click();
  const more = page.getByRole("button", { name: "One more" });
  for (let tap = 0; tap < 4; tap++) await more.click();
  await expect(chosen(page)).toContainText("5 x Masala Dosa");
  const quantities = sent(calls, ITEMS).map((body) => (body as { quantity: number }).quantity);
  expect(quantities.at(-1)).toBe(5);
  expect(quantities.length).toBeLessThan(5);
});

test("a dish that is refused goes back, with the reason", async ({ page }) => {
  await openGroup(page, JOINED, {
    [ITEMS]: problem(409, "ALLERGEN_CONFLICT", "Contains soy, which the user is allergic to."),
  });
  await page.getByRole("button", { name: "Add Masala Dosa" }).click();
  await expect(page.getByRole("alert").getByText("which you are allergic to")).toBeVisible();
  await expect(page.getByRole("button", { name: "Add Masala Dosa" })).toBeVisible();
});

test("what does not fit the group is listed with the reason and cannot be added", async ({ page }) => {
  await openGroup(page, JOINED);
  await page.getByText("1 dish does not fit the food rules").click();
  await expect(page.getByText("Does not fit the food rules of this group order")).toBeVisible();
  await expect(page.getByRole("button", { name: /Chicken/ })).toHaveCount(0);
});

test("the page follows the others until the host has ordered", async ({ page }) => {
  const states: Group[] = [
    withOwn(HOSTED, "d1", "Idli Sambar", 2),
    { ...HOSTED, status: "closed" },
    { ...HOSTED, status: "ordered" },
  ].map((group) => ({
    ...group,
    is_host: false,
    code: null,
    members: group.members.map((person) => ({ ...person, is_you: !person.is_you })),
  }) as Group);
  states[0]!.members[1]!.items = [{ dish_id: "d2", name: "Large", quantity: 1, line_total: 170 }];
  let step: () => void = () => {};
  const { calls } = await openGroup(page, JOINED, {
    [EVENTS]: async () => {
      await new Promise<void>((resolve) => (step = resolve));
      return groupEvent(states.shift()!);
    },
  });
  const listening = (times: number) =>
    expect.poll(() => sent(calls, EVENTS).length, { timeout: 8000 }).toBe(times);
  await listening(1);
  step();
  await expect(chosen(page)).toContainText("1 x Large");
  await listening(2);
  step();
  await expect(status(page)).toContainText("Asha is checking out");
  await expect(page.getByRole("region", { name: "Choose your dishes" })).toHaveCount(0);
  await listening(3);
  step();
  await expect(status(page)).toContainText("Asha has ordered.");
  // It is over, so nobody listens any more.
  await page.waitForTimeout(1500);
  expect(sent(calls, EVENTS)).toHaveLength(3);
});

test("the host closes the group, and is asked about another cart first", async ({ page }) => {
  const closed: ClosedGroup = {
    group: { ...HOSTED, status: "closed" },
    cart: CART,
    skipped: [{ name: "Rava Upma", reason: "Contains gluten, which the user is allergic to." }],
  };
  const { calls } = await openGroup(page, HOSTED, {
    "GET /api/cart": { body: { ...CART, restaurant: { ...CART.restaurant!, name: "Wok House 3" } } },
    "POST /api/groups/g1/close": (request) =>
      (request.postDataJSON() as { replace_cart: boolean }).replace_cart
        ? { body: closed }
        : problem(409, "CART_RESTAURANT_CONFLICT", "Another restaurant."),
  });
  await page.getByRole("button", { name: "Put everything in my cart" }).click();
  await expect(page.getByText("Your cart has dishes from Wok House 3")).toBeVisible();
  await page.getByRole("button", { name: "Start a new cart" }).click();
  await expect(status(page)).toBeFocused();
  await expect(status(page)).toContainText("Nothing is ordered yet.");
  await expect(status(page)).toContainText("Rava Upma: Contains gluten, which you are allergic to.");
  await expect(page.getByRole("link", { name: "Go to checkout" })).toBeVisible();
  await expect(page.getByRole("region", { name: "Invite friends" })).toHaveCount(0);
  expect(sent(calls, "POST /api/groups/g1/close")).toEqual([
    { replace_cart: false },
    { replace_cart: true },
  ]);
});

test("cancelling asks first", async ({ page }) => {
  const { calls } = await openGroup(page, HOSTED, {
    "POST /api/groups/g1/cancel": { body: { ...HOSTED, status: "cancelled" } },
  });
  await page.getByRole("button", { name: "Cancel group order for everybody" }).click();
  expect(sent(calls, "POST /api/groups/g1/cancel")).toHaveLength(0);
  await page.getByRole("button", { name: "Yes, cancel it" }).click();
  await expect(status(page)).toContainText("You cancelled this group order.");
  await expect(status(page)).toBeFocused();
});

test("an empty group cannot be closed", async ({ page }) => {
  await openGroup(page, withOwn(HOSTED, "d1", "Idli Sambar", 0));
  await expect(page.getByRole("button", { name: "Put everything in my cart" })).toBeDisabled();
});

test("the link can be copied, and shared on a phone", async ({ page, context }) => {
  await context.grantPermissions(["clipboard-read", "clipboard-write"]);
  await page.addInitScript(() => {
    Object.assign(navigator, {
      share: async (data: object) => Object.assign(window, { shared: data }),
    });
  });
  await openGroup(page, HOSTED);
  const link = `${new URL(page.url()).origin}/join/${HOSTED.code}`;
  await page.getByRole("button", { name: "Copy the link" }).click();
  await expect(page.getByText("Copied.")).toBeVisible();
  expect(await page.evaluate(() => navigator.clipboard.readText())).toBe(link);
  await page.getByRole("button", { name: "Share the link" }).click();
  expect(await page.evaluate(() => (window as unknown as { shared: object }).shared)).toEqual({
    text: "Choose your food with me at Spice Corner 12:",
    url: link,
  });
});
