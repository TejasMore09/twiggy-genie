/** The checkout page and the offers. The answers of Genie are a recorded conversation. */
import { expect, test, type Page } from "@playwright/test";

import type { Cart, Conversation } from "../lib/api.ts";
import type { ChatEvent } from "../lib/chat.ts";
import {
  ACCOUNT,
  answer,
  CART,
  CART_WITH_OFFER,
  CHAT_PATH,
  EMPTY_CART,
  HOUSE,
  OFFER,
  OFFICE,
  orderOf,
  placedAgo,
  PLACES,
  playApi,
  previewFor,
  previewOf,
  problem,
  returning,
  savedUntil,
  sessionEndsAt,
  type TurnName,
} from "./api.ts";

const SIGNED_IN = { "GET /api/me": { body: ACCOUNT } };
const ORDER_PATH = `/orders/${orderOf("placed").id}`;
const session_id = CHAT_PATH.replace("/api/chat/", "");
/** An offer that needs more in the cart. */
const TOO_SMALL = { ...OFFER, applies: false, missing_amount: 177, discount: 0 };

type Changes = NonNullable<Parameters<typeof playApi>[1]>;

const withCart = (cart: Cart) => ({ "GET /api/cart": { body: cart } });

/** The checkout with something in the cart. Genie gives these answers, one after the other. */
async function openCheckout(
  page: Page,
  answers: (TurnName | ChatEvent[])[] = [],
  changes: Changes = {},
) {
  await returning(page);
  const api = await playApi(page, {
    ...SIGNED_IN,
    ...withCart(CART),
    "POST /api/chat": () => {
      const next = answers.shift()!;
      if (next === "placed") api.handlers["GET /api/cart"] = { body: EMPTY_CART };
      return answer(next);
    },
    [`GET /api${ORDER_PATH}`]: () => ({ body: placedAgo(5) }),
    ...changes,
  });
  await page.goto("/checkout");
  await expect(page.getByRole("heading", { name: "Checkout" })).toBeVisible();
  const sent = (name = "POST /api/chat") =>
    api.calls.filter((call) => call.name === name).map(({ body }) => body);
  return { ...api, sent };
}

const review = (page: Page) => page.getByRole("button", { name: /^Review order/ });
const offerBox = (page: Page) => page.getByRole("region", { name: "Offer" });

test.describe("checkout", () => {
  test("from the choices to the order, with an offer and a second question", async ({ page }) => {
    const answers = [previewFor(CART_WITH_OFFER), previewFor(CART_WITH_OFFER, "warning"), "placed"];
    const { sent, handlers } = await openCheckout(page, answers as ChatEvent[][], {
      "PUT /api/cart/offer": () => {
        handlers["GET /api/cart"] = { body: CART_WITH_OFFER };
        return { body: CART_WITH_OFFER };
      },
    });
    await expect(page.getByRole("radio", { name: "Pay on delivery" })).toBeChecked();
    await page.getByRole("radio", { name: "UPI demo" }).check();
    await expect(page.getByText("Demo: no real payment")).toBeVisible();
    await expect(review(page)).toHaveText("Review order, ₹456");
    await offerBox(page).getByRole("button", { name: "Use the offer" }).click();
    await expect(page.getByRole("region", { name: "Bill" }).getByText("−₹45")).toBeVisible();
    await page.getByRole("button", { name: "Review order, ₹411" }).click();

    const card = page.getByRole("region", { name: "Your order" });
    await expect(card.getByText("−₹45")).toBeVisible();
    // Until this moment nothing could have been ordered.
    expect(sent()).toEqual([{ action: "preview", payment_method: "upi_demo", session_id: null }]);
    await card.getByRole("button", { name: "Confirm, ₹411" }).click();
    const warning = page.getByRole("region", { name: "Please check once more" });
    await expect(warning.getByText("exceeds your budget")).toBeVisible();
    await warning.getByRole("button", { name: "Order anyway, ₹411" }).click();

    await expect(page).toHaveURL(ORDER_PATH);
    await expect(page.getByRole("heading", { name: "Placed" })).toBeVisible();
    const confirm = (name: "preview" | "warning") => ({
      action: "confirm",
      confirmation_id: previewOf(name).confirmation_id,
      session_id,
    });
    expect(sent().slice(1)).toEqual([confirm("preview"), confirm("warning")]);
    expect(sent("PUT /api/cart/offer")).toEqual([{ code: OFFER.code }]);
  });

  test("the way back from the new order is not the checkout", async ({ page }) => {
    await openCheckout(page, ["preview", "placed"], { "GET /api/orders": { body: { orders: [] } } });
    await page.goto("/orders");
    await page.goto("/checkout");
    await review(page).click();
    await page.getByRole("button", { name: /^Confirm/ }).click();
    await expect(page).toHaveURL(ORDER_PATH);
    await page.goBack();
    await expect(page).toHaveURL("/orders");
  });

  test("the way to pay is the one from the profile until another is chosen", async ({ page }) => {
    const profile = { ...ACCOUNT.profile, payment_preference: "upi_demo" as const };
    const { sent } = await openCheckout(page, ["preview", "preview"], {
      "GET /api/me": { body: { ...ACCOUNT, profile } },
    });
    await expect(page.getByRole("radio", { name: "UPI demo" })).toBeChecked();
    await page.getByRole("radio", { name: "Pay on delivery" }).check();
    await review(page).click();
    await page.getByRole("button", { name: "Back" }).click();
    // Back at the choices, they are as they were, and the keyboard goes on from there.
    await expect(page.getByRole("radio", { name: "Pay on delivery" })).toBeChecked();
    await page.keyboard.press("Tab");
    await expect(page.getByRole("button", { name: "One less" })).toBeFocused();
    await page.getByRole("radio", { name: "UPI demo" }).check();
    await review(page).click();
    await expect(page.getByRole("button", { name: /^Confirm/ })).toBeVisible();
    expect(sent()).toMatchObject([
      { payment_method: "pay_on_delivery" },
      { payment_method: "upi_demo", session_id },
    ]);
  });

  test("a cart that changed after the preview is shown again, not ordered", async ({ page }) => {
    const changed = previewFor(CART_WITH_OFFER);
    const text = "Something changed since the preview, so I did not order it.";
    changed.splice(-1, 0, { event: "text.delta", data: { text } });
    const { sent, handlers } = await openCheckout(page, ["preview", changed]);
    await review(page).click();
    await expect(page.getByRole("button", { name: "Confirm, ₹456" })).toBeVisible();
    handlers["GET /api/cart"] = { body: CART_WITH_OFFER };
    await page.getByRole("button", { name: "Confirm, ₹456" }).click();
    await expect(page.getByText(text).first()).toBeVisible();
    await expect(page.getByRole("button", { name: "Confirm, ₹411" })).toBeVisible();
    await expect(page).toHaveURL("/checkout");
    expect(sent()).toHaveLength(2);
  });

  test("an answer without a preview says why, and never shows an older one", async ({ page }) => {
    const closed: ChatEvent[] = [
      { event: "turn.started", data: { session_id } },
      { event: "text.delta", data: { text: "Spice Corner is closed now." } },
    ];
    const finished = previewFor(CART).at(-1)!;
    await openCheckout(page, ["preview", [...closed, finished]]);
    await review(page).click();
    await page.getByRole("button", { name: "Back" }).click();
    await review(page).click();
    await expect(page.getByText("Spice Corner is closed now.").first()).toBeVisible();
    await expect(page.getByRole("region", { name: "Your order" })).toHaveCount(0);
    await page.getByRole("button", { name: "Back" }).click();
    await expect(review(page)).toBeVisible();
  });

  test("a preview that fails can be asked for again", async ({ page }) => {
    const { handlers, sent } = await openCheckout(page, [], {
      "POST /api/chat": problem(500, "INTERNAL", "Something went wrong."),
    });
    await review(page).click();
    await expect(page.getByText("Something went wrong.").first()).toBeVisible();
    handlers["POST /api/chat"] = answer("preview");
    await page.getByRole("button", { name: "Try again" }).click();
    await expect(page.getByRole("button", { name: /^Confirm/ })).toBeVisible();
    expect(sent()).toMatchObject([{ action: "preview" }, { action: "preview" }]);
  });

  test("a connection lost while ordering still leads to the order, once", async ({ page }) => {
    const { handlers, sent } = await openCheckout(page, ["preview"]);
    await review(page).click();
    const confirm = page.getByRole("button", { name: /^Confirm/ });
    await expect(confirm).toBeVisible();
    const placed = answer("placed").body as string;
    handlers["POST /api/chat"] = {
      body: placed.slice(0, placed.indexOf("event: order.updated")),
      headers: { "Content-Type": "text/event-stream" },
    };
    // The recorded user wrote "yes". The server saves the button as "Confirm".
    const saved = savedUntil("placed").body as Conversation;
    saved.messages.at(-2)!.content = "Confirm";
    handlers[`GET ${CHAT_PATH}`] = { body: saved };
    await confirm.click();
    await expect(page).toHaveURL(ORDER_PATH);
    expect(sent()).toHaveLength(2);
  });

  test("a double tap sends one message", async ({ page }) => {
    const { sent } = await openCheckout(page, ["preview", "placed"]);
    await review(page).dblclick();
    await expect(page.getByRole("button", { name: /^Confirm/ })).toBeVisible();
    expect(sent()).toHaveLength(1);
  });

  test("a demo account cannot add an address here", async ({ page }) => {
    await openCheckout(page, [], {
      "GET /api/me": { body: { ...ACCOUNT, is_demo: true } },
      "GET /api/addresses": { body: [HOUSE] },
    });
    await expect(page.getByRole("radio", { name: "Home" })).toBeVisible();
    await expect(page.getByRole("button", { name: "Add an address" })).toHaveCount(0);
  });

  test("an empty cart leads to the restaurants", async ({ page }) => {
    await openCheckout(page, [], withCart(EMPTY_CART));
    await expect(page.getByText("Your cart is empty.")).toBeVisible();
    await expect(page.getByRole("link", { name: "Find something to eat" })).toHaveAttribute(
      "href",
      "/explore",
    );
    await expect(review(page)).toHaveCount(0);
  });

  test("it needs an account, and comes back after the login", async ({ page }) => {
    await playApi(page);
    await page.goto("/checkout");
    await expect(page).toHaveURL("/login?next=%2Fcheckout");
  });

  test("a session that ends there leads to login and back", async ({ page }) => {
    await openCheckout(page, [], sessionEndsAt("POST /api/chat"));
    await review(page).click();
    await expect(page).toHaveURL("/login?next=%2Fcheckout");
  });
});

test.describe("where food goes", () => {
  const office = (page: Page) => page.getByRole("radio", { name: "Office" });
  const home = (page: Page) => page.getByRole("radio", { name: "Home" });

  test("another address is saved at once, and the review waits for it", async ({ page }) => {
    const moved = { ...CART, eta_minutes: 55 };
    const { calls, handlers } = await openCheckout(page, [], {
      [`POST /api/addresses/${OFFICE.id}/use`]: () => {
        handlers["GET /api/cart"] = { body: moved };
        return { status: 204, delay: 500 };
      },
    });
    await expect(home(page)).toBeChecked();
    await office(page).check();
    await expect(review(page)).toBeDisabled();
    await expect(page.getByText("Arrives in about 55 min")).toBeVisible();
    await expect(review(page)).toBeEnabled();
    await expect(office(page)).toBeChecked();
    expect(calls.filter(({ name }) => name.endsWith("/use"))).toHaveLength(1);
  });

  test("with quick changes, the last address wins", async ({ page }) => {
    const third = { ...OFFICE, id: "a3", label: "Parents" };
    const slow = { status: 204, delay: 300 };
    const { calls } = await openCheckout(page, [], {
      "GET /api/addresses": { body: [HOUSE, OFFICE, third] },
      "POST /api/addresses/a2/use": slow,
      "POST /api/addresses/a3/use": slow,
    });
    await home(page).focus();
    await page.keyboard.press("ArrowDown");
    await page.keyboard.press("ArrowDown");
    await expect(review(page)).toBeDisabled();
    await expect(review(page)).toBeEnabled();
    await expect(page.getByRole("radio", { name: "Parents" })).toBeChecked();
    const used = calls.map(({ name }) => name).filter((name) => name.endsWith("/use"));
    expect(used.at(-1)).toBe("POST /api/addresses/a3/use");
  });

  test("an address that could not be saved is not shown as chosen", async ({ page }) => {
    await openCheckout(page, [], {
      [`POST /api/addresses/${OFFICE.id}/use`]: problem(500, "INTERNAL", "Something went wrong."),
    });
    await office(page).click();
    await expect(page.getByText("Something went wrong.")).toBeVisible();
    await expect(home(page)).toBeChecked();
  });

  test("a new address is used for this order", async ({ page }) => {
    const { sent, calls } = await openCheckout(page, [], {
      "POST /api/addresses": { status: 201, body: { ...OFFICE, id: "a9", label: "Hostel" } },
      "POST /api/addresses/a9/use": { status: 204 },
    });
    await page.getByRole("button", { name: "Add an address" }).click();
    await page.getByLabel("Name of this address").fill("Hostel");
    await page.getByLabel("City").selectOption("Pune");
    await page.getByLabel("Area").selectOption("Viman Nagar");
    await page.getByLabel("Address", { exact: true }).fill("Room 7");
    await page.getByRole("button", { name: "Save address" }).click();
    await expect(page.getByRole("radio", { name: "Hostel" })).toBeChecked();
    await expect(review(page)).toBeEnabled();
    expect(sent("POST /api/addresses")).toMatchObject([{ label: "Hostel", city: "Pune" }]);
    expect(calls.map(({ name }) => name)).toContain("POST /api/addresses/a9/use");
  });

  test("an address in another city warns before the review", async ({ page }) => {
    const message = "The restaurant is in Pune, but the user's address is in Bengaluru.";
    const warnings = [{ code: "OUT_OF_DELIVERY_AREA", message }];
    await openCheckout(page, [], withCart({ ...CART, warnings, eta_minutes: null }));
    await expect(page.getByText("but your address is in Bengaluru")).toBeVisible();
  });
});

test.describe("offers", () => {
  test("an offer is used and removed with the same button", async ({ page }) => {
    const { sent } = await openCheckout(page, [], {
      "PUT /api/cart/offer": (request) => {
        const { code } = request.postDataJSON() as { code: string | null };
        return { body: code ? CART_WITH_OFFER : CART };
      },
    });
    await expect(offerBox(page).getByText("Would save you ₹45.")).toBeVisible();
    await offerBox(page).getByRole("button", { name: "Use the offer" }).focus();
    await page.keyboard.press("Enter");
    await expect(offerBox(page).getByText("You save ₹45.")).toBeVisible();
    await expect(offerBox(page).getByRole("button", { name: "Remove the offer" })).toBeFocused();
    await page.keyboard.press("Enter");
    await expect(offerBox(page).getByText("Would save you ₹45.")).toBeVisible();
    await expect(review(page)).toHaveText("Review order, ₹456");
    expect(sent("PUT /api/cart/offer")).toEqual([{ code: OFFER.code }, { code: null }]);
  });

  test("the offer waits until a tap on a dish is saved", async ({ page }) => {
    const { calls } = await openCheckout(page, [], {
      "POST /api/cart/items": { body: CART, delay: 800 },
      "PUT /api/cart/offer": { body: CART_WITH_OFFER },
    });
    await page.getByRole("button", { name: "One more" }).click();
    await offerBox(page).getByRole("button", { name: "Use the offer" }).click();
    const changes = () =>
      calls.map(({ name }) => name).filter((name) => /^(POST|PUT)/.test(name));
    await expect.poll(changes).toEqual(["POST /api/cart/items"]);
    await page.waitForTimeout(300);
    expect(changes()).toEqual(["POST /api/cart/items"]);
    await expect(offerBox(page).getByText("You save ₹45.")).toBeVisible();
    expect(changes()).toEqual(["POST /api/cart/items", "PUT /api/cart/offer"]);
  });

  test("an offer that needs more says how much, and cannot be used", async ({ page }) => {
    await openCheckout(page, [], withCart({ ...CART, available_offers: [TOO_SMALL] }));
    await expect(offerBox(page).getByText("Add ₹177 more to use it.")).toBeVisible();
    await expect(offerBox(page).getByRole("button")).toHaveCount(0);
  });

  test("an offer that stopped working can still be removed", async ({ page }) => {
    await openCheckout(page, [], {
      ...withCart({ ...CART, offer: TOO_SMALL, available_offers: [] }),
      "PUT /api/cart/offer": { body: { ...CART, available_offers: [TOO_SMALL] } },
    });
    await expect(page.getByText("Discount")).toHaveCount(0);
    await offerBox(page).getByRole("button", { name: "Remove the offer" }).click();
    await expect(offerBox(page).getByRole("button")).toHaveCount(0);
    await expect(offerBox(page)).toBeFocused();
  });

  test("a refused offer says why, and the total stays", async ({ page }) => {
    const message = "This offer needs ₹177 more in the cart.";
    await openCheckout(page, [], {
      "PUT /api/cart/offer": problem(409, "OFFER_NOT_APPLICABLE", message, "Call add_to_cart."),
    });
    await offerBox(page).getByRole("button", { name: "Use the offer" }).click();
    await expect(offerBox(page).getByText(message)).toBeVisible();
    await expect(page.getByText("add_to_cart")).toHaveCount(0);
    await expect(review(page)).toHaveText("Review order, ₹456");
  });

  test("no offer, no box", async ({ page }) => {
    await openCheckout(page, [], withCart({ ...CART, available_offers: [] }));
    await expect(review(page)).toBeVisible();
    await expect(offerBox(page)).toHaveCount(0);
  });

  test("the home page and the list show who has one", async ({ page }) => {
    await returning(page);
    const { calls } = await playApi(page, {
      ...SIGNED_IN,
      "GET /api/restaurants": { body: PLACES },
    });
    await page.goto("/");
    const offers = page.getByRole("region", { name: "Offers near you" });
    await expect(offers.getByRole("listitem")).toHaveCount(2);
    await expect(offers.getByText("20% off up to ₹80, from ₹299")).toBeVisible();
    await expect(offers.getByRole("link", { name: "Wok House 3" })).toHaveAttribute(
      "href",
      "/explore/r2",
    );
    await page.goto("/explore");
    const row = (name: string) => page.getByRole("listitem").filter({ hasText: name });
    await expect(row("Spice Corner 12").getByText("₹40 off, from ₹249")).toBeVisible();
    await expect(row("Wok House 3").getByText(" off")).toHaveCount(0);
    await page.getByRole("button", { name: "Filters", exact: true }).click();
    await page.getByRole("checkbox", { name: "With an offer" }).click();
    await expect(page.getByRole("checkbox", { name: "With an offer" })).toBeChecked();
    await expect(page).toHaveURL("/explore?has_offer=true");
    expect(calls.at(-1)!.name).toBe("GET /api/restaurants");
  });

  test("the card in the chat leads to the checkout", async ({ page }) => {
    await returning(page, { withChat: true });
    await playApi(page, {
      ...SIGNED_IN,
      [`GET ${CHAT_PATH}`]: savedUntil("preview"),
      "GET /api/cart": { body: CART },
    });
    await page.goto("/");
    await page.getByRole("link", { name: "Change address or payment" }).click();
    await expect(page).toHaveURL("/checkout");
    // First the choices, not the preview that is still open in the chat.
    await expect(review(page)).toBeEnabled();
    await expect(page.getByRole("button", { name: /^Confirm/ })).toHaveCount(0);
  });
});
