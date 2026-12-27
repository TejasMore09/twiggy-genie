/** Talking to Genie, ordering, and the cart. The answers are a recorded conversation. */
import { expect, test, type Page } from "@playwright/test";

import type { Cart } from "../lib/api.ts";
import {
  ACCOUNT,
  answer,
  CART,
  CART_WITH_OFFER,
  CHAT_PATH,
  EMPTY_CART,
  eventsOf,
  liveStream,
  orderOf,
  playApi,
  previewOf,
  problem,
  returning,
  savedUntil,
  SIGNED_OUT,
  sse,
  type TurnName,
} from "./api.ts";

const SIGNED_IN = { "GET /api/me": { body: ACCOUNT } };
const HELLO = { name: "Hello, Asha" };
const LINE = CART.items[0]!;

type Changes = NonNullable<Parameters<typeof playApi>[1]>;

/** The home page of someone who is signed in. Genie gives these answers, one after the other. */
async function openHome(page: Page, answers: TurnName[] = [], changes: Changes = {}) {
  await returning(page);
  const api = await playApi(page, {
    ...SIGNED_IN,
    "POST /api/chat": () => {
      const next = answers.shift()!;
      const isFull = next === "preview" || next === "warning";
      api.handlers["GET /api/cart"] = { body: isFull ? CART : EMPTY_CART };
      return answer(next);
    },
    ...changes,
  });
  await page.goto("/");
  await expect(page.getByRole("heading", HELLO)).toBeVisible();
  return { ...api, sent: () => bodies(api.calls, "POST /api/chat") };
}

/** The home page with an earlier conversation, up to this turn. */
async function openChat(page: Page, turn: TurnName, changes: Changes = {}) {
  await returning(page, { withChat: true });
  const api = await playApi(page, {
    ...SIGNED_IN,
    [`GET ${CHAT_PATH}`]: savedUntil(turn),
    "GET /api/cart": { body: CART },
    ...changes,
  });
  await page.goto("/");
  await expect(page.getByRole("list", { name: "Conversation" })).toBeVisible();
  return { ...api, sent: () => bodies(api.calls, "POST /api/chat") };
}

function bodies(calls: { name: string; body: unknown }[], name: string) {
  return calls.filter((call) => call.name === name).map(({ body }) => body);
}

/** What the user said, as it stands in the conversation. */
const bubble = (page: Page, message: string) =>
  page.getByText(`You: ${message}`, { exact: true });

async function write(page: Page, message: string) {
  await page.getByLabel("Message to Genie").fill(message);
  await page.keyboard.press("Enter");
}

const withQuantity = (quantity: number): Cart =>
  quantity === 0
    ? EMPTY_CART
    : {
        ...CART,
        items: [{ ...LINE, quantity, line_total: quantity * LINE.unit_price }],
        total: quantity * LINE.unit_price,
      };

test.describe("ordering", () => {
  test("from the first message to a placed order, only with buttons", async ({ page }) => {
    const { sent } = await openHome(page, ["comparison", "preview", "warning", "placed"]);
    await page.getByRole("button", { name: "Idli sambar for breakfast" }).click();
    const choices = page.getByRole("region", { name: "Dishes to choose from" });
    await expect(choices).toBeVisible();
    // Asha is allergic to sesame, which no menu tracks. Every dish says so.
    const dishes = await choices.getByRole("heading", { level: 3 }).count();
    await expect(choices.getByText("Not checked for sesame. Ask the restaurant.")).toHaveCount(dishes);
    await page
      .getByRole("list", { name: "Suggestions" })
      .getByRole("button", { name: "Kadai Paneer (Special)" })
      .click();
    await page.getByRole("button", { name: "Confirm, ₹456" }).click();

    const warning = page.getByRole("region", { name: "Please check once more" });
    await expect(warning.getByText("exceeds your budget ₹250")).toBeVisible();
    await expect(warning.getByText("does not track sesame")).toBeVisible();
    await expect(page.getByRole("button", { name: /^Confirm/ })).toHaveCount(0);
    await warning.getByRole("button", { name: "Order anyway, ₹456" }).click();

    const status = page.getByRole("region", { name: "Order status" });
    await expect(status.getByRole("heading", { name: "Placed" })).toBeVisible();
    await expect(page.getByText("Ordered: ₹456")).toBeVisible();
    const session_id = CHAT_PATH.replace("/api/chat/", "");
    const confirm = (name: "preview" | "warning") => ({
      action: "confirm",
      confirmation_id: previewOf(name).confirmation_id,
      session_id,
    });
    expect(sent()).toEqual([
      { message: "Idli sambar for breakfast", session_id: null },
      { message: "Kadai Paneer (Special)", session_id },
      confirm("preview"),
      confirm("warning"),
    ]);
  });

  test("the focus goes to the new answer when the button is gone", async ({ page }) => {
    await openChat(page, "preview", { "POST /api/chat": answer("warning") });
    await page.getByRole("button", { name: /^Confirm/ }).focus();
    await page.keyboard.press("Enter");
    await expect(page.getByRole("button", { name: /^Order anyway/ })).toBeVisible();
    await expect(page.locator("[data-answer]").last()).toBeFocused();
    await page.keyboard.press("Tab");
    await page.keyboard.press("Tab");
    await expect(page.getByRole("button", { name: /^Order anyway/ })).toBeFocused();
  });

  test("the card shows everything that will be ordered", async ({ page }) => {
    await openChat(page, "preview");
    const card = page.getByRole("region", { name: "Your order" });
    const { cart, eta_minutes } = previewOf("preview");
    const { rating, distance_km } = cart.restaurant!;
    for (const text of [
      `${LINE.quantity} x ${LINE.name}`,
      "₹456",
      `Arrives in about ${eta_minutes} min`,
      "12, 100 Feet Road, Kothrud, Pune",
      `${rating.toFixed(1)} of 5 stars for the restaurant`,
      `${distance_km!.toFixed(1)} km away`,
      "Valid for",
    ]) {
      await expect(card).toContainText(text);
    }
    await expect(card.getByRole("button")).toHaveText(["Confirm, ₹456", "Cancel"]);
  });

  test("the card names the way to pay that the user prefers", async ({ page }) => {
    const { body } = savedUntil("preview") as { body: object };
    const saved = JSON.stringify(body).replaceAll("pay_on_delivery", "upi_demo");
    await openChat(page, "preview", { [`GET ${CHAT_PATH}`]: { body: JSON.parse(saved) } });
    const card = page.getByRole("region", { name: "Your order" });
    await expect(card).toContainText("UPI. This is a demo, so no real payment is taken.");
  });

  test("the card is whole while its answer still arrives", async ({ page }) => {
    // Seen on a phone: until the last event, the new preview was one grey line.
    const live = await liveStream(page);
    await openHome(page, [], { "GET /api/cart": { body: CART } });
    await write(page, "2 Kadai Paneer");
    await live.send(eventsOf("preview").slice(0, -1));
    await expect(page.getByRole("button", { name: /^Confirm/ })).toBeDisabled();
    await expect(page.getByText("An earlier preview")).toHaveCount(0);
    await live.send(eventsOf("preview").slice(-1));
    await expect(page.getByRole("button", { name: /^Confirm/ })).toBeEnabled();
  });

  test("Cancel orders nothing, and says so", async ({ page }) => {
    const [started, firstTool, firstResult] = eventsOf("preview");
    const decision = { kind: "confirm", rule: "DECLINED", reason: "" };
    const { sent } = await openChat(page, "preview", {
      "POST /api/chat": {
        body: sse([
          started!,
          firstTool!,
          firstResult!,
          { event: "decision", data: decision },
          { event: "text.delta", data: { text: "Okay, I won't order it." } },
          eventsOf("preview").at(-1)!,
        ]),
        headers: { "Content-Type": "text/event-stream" },
      },
    });
    await page.getByRole("button", { name: "Cancel" }).click();
    await expect(page.getByText("Not ordered: ₹456")).toBeVisible();
    await expect(page.getByRole("button", { name: /^Confirm/ })).toHaveCount(0);
    // "Cancel" alone could be about the last order, if no preview were open.
    expect(sent()).toMatchObject([{ message: "No, don’t order" }]);
  });

  test("after another message, the card stays but must be shown again", async ({ page }) => {
    await openChat(page, "preview", { "POST /api/chat": answer("dishes") });
    await expect(page.getByRole("button", { name: /^Confirm/ })).toBeVisible();
    await write(page, "any paneer under 100?");
    await expect(page.getByText("We talked about something else since.")).toBeVisible();
    await expect(page.getByRole("button", { name: /^Confirm/ })).toHaveCount(0);
    await expect(page.getByRole("button", { name: "Show my order again" })).toBeEnabled();
  });

  test("only the newest preview is a card", async ({ page }) => {
    await openChat(page, "preview", { "POST /api/chat": answer("warning") });
    await page.getByRole("button", { name: /^Confirm/ }).click();
    await expect(page.getByRole("button", { name: /^Order anyway/ })).toBeVisible();
    await expect(page.getByText("An earlier preview: ₹456")).toHaveCount(1);
    await expect(page.getByRole("region", { name: "Your order" })).toHaveCount(0);
  });

  test("a failed answer leaves the preview as it was", async ({ page }) => {
    const [started] = eventsOf("dishes");
    const data = { code: "LLM_UNAVAILABLE", message: "Genie is very busy.", retryable: true };
    await openChat(page, "preview", {
      "POST /api/chat": {
        body: sse([started!, { event: "error", data }]),
        headers: { "Content-Type": "text/event-stream" },
      },
    });
    await write(page, "something else");
    await expect(page.getByText("Genie is very busy.").first()).toBeVisible();
    await expect(page.getByRole("button", { name: "Try again" })).toBeVisible();
    await expect(page.getByRole("button", { name: /^Confirm/ })).toBeEnabled();
  });

  test("a cart that changed next to the chat needs a new preview", async ({ page }) => {
    const { sent } = await openChat(page, "preview", {
      "POST /api/cart/items": { body: withQuantity(3) },
      "POST /api/chat": answer("preview"),
    });
    await expect(page.getByRole("button", { name: /^Confirm/ })).toBeVisible();
    await page.getByRole("button", { name: "One more" }).first().click();
    await expect(page.getByText("Your cart has changed since this preview.")).toBeVisible();
    await expect(page.getByRole("button", { name: /^Confirm/ })).toHaveCount(0);
    await page.getByRole("button", { name: "Show my order again" }).click();
    await expect(bubble(page, "Show my order")).toBeVisible();
    expect(sent()).toMatchObject([{ action: "preview" }]);
  });

  test("so does another offer or another address", async ({ page }) => {
    const { handlers } = await openChat(page, "preview");
    const confirm = page.getByRole("button", { name: /^Confirm/ });
    const show = async (cart: Cart) => {
      handlers["GET /api/cart"] = { body: cart };
      await page.evaluate(() => window.dispatchEvent(new Event("online")));
    };
    await expect(confirm).toBeVisible();
    await show(CART_WITH_OFFER);
    await expect(page.getByText("Your cart has changed since this preview.")).toBeVisible();
    await show(CART);
    await expect(confirm).toBeVisible();
    await show({
      ...CART,
      delivery_address: { ...CART.delivery_address, address_line: "4th floor, Phoenix Road" },
    });
    await expect(page.getByText("Your cart has changed since this preview.")).toBeVisible();
    await expect(confirm).toHaveCount(0);
  });

  test("a preview counts down and expires", async ({ page }) => {
    await page.clock.install();
    await openChat(page, "preview");
    await expect(page.getByText(/Valid for (10:00|9:5\d)/)).toBeVisible();
    await page.clock.runFor("09:00");
    await expect(page.getByText(/Valid for (1:00|0:5\d)/)).toBeVisible();
    await page.clock.runFor("01:05");
    await expect(page.getByText("This preview has expired")).toBeVisible();
    await expect(page.getByRole("button", { name: /^Confirm/ })).toHaveCount(0);
  });

  test("the phone's clock may be wrong", async ({ page }) => {
    // The preview is new, but this phone is an hour ahead.
    const Date_ = new Date().toUTCString();
    await page.clock.install({ time: Date.now() + 3_600_000 });
    await openChat(page, "preview", {
      [`GET ${CHAT_PATH}`]: { ...savedUntil("preview"), headers: { Date: Date_ } },
      "GET /api/cart": { body: CART, headers: { Date: Date_ } },
    });
    await expect(page.getByRole("button", { name: /^Confirm/ })).toBeVisible();
  });

  test("the order moves on by itself", async ({ page }) => {
    await page.clock.install();
    await openChat(page, "placed");
    const status = page.getByRole("region", { name: "Order status" });
    await expect(status.getByText("cancel my order")).toBeVisible();
    // Eight delivery minutes at 6x speed.
    await page.clock.runFor("01:25");
    await expect(status.getByRole("heading", { name: "Being prepared" })).toBeVisible();
    await expect(status.locator("[aria-current=step]")).toContainText("Being prepared");
    await expect(status.getByText("cancel my order")).toHaveCount(0);
    await page.clock.runFor("06:00");
    await expect(status.getByRole("heading", { name: "Delivered" })).toBeVisible();
    await expect(status.getByText("min left")).toHaveCount(0);
  });

  test("an order has one card, and a cancelled one says so", async ({ page }) => {
    const order = orderOf("tracking");
    const cancelled = {
      ...order,
      status: "CANCELLED" as const,
      minutes_remaining: null,
      timeline: [order.timeline[0]!, { status: "CANCELLED" as const, at: order.placed_at }],
    };
    const events = eventsOf("tracking").map((event) =>
      event.event === "order.updated" ? { ...event, data: { order: cancelled } } : event,
    );
    await openChat(page, "placed", {
      "POST /api/chat": {
        body: sse(events),
        headers: { "Content-Type": "text/event-stream" },
      },
    });
    await write(page, "cancel my order");
    const status = page.getByRole("region", { name: "Order status" });
    await expect(status.getByRole("heading", { name: "Cancelled" })).toBeVisible();
    await expect(status).toHaveCount(1);
  });
});

test.describe("the conversation", () => {
  test("each step shows while Genie works, and folds away afterwards", async ({ page }) => {
    const live = await liveStream(page);
    await openHome(page);
    const [started, firstTool, firstResult, search, ...others] = eventsOf("comparison");
    await write(page, "paneer biryani");
    await expect(page.getByText("Reading your message…")).toBeVisible();
    await live.send([started!, firstTool!]);
    await expect(page.getByText("Look at your cart", { exact: true })).toBeVisible();
    await expect(page.getByText("Reading your message…")).toHaveCount(0);
    await live.send([firstResult!]);
    await expect(page.getByText("Look at your cart: The cart is empty")).toBeVisible();
    // The model reads the message now, and nothing else would show that.
    await expect(page.getByText("Working out what you would like…")).toBeVisible();
    await live.send([search!]);
    await expect(page.getByText("Search for “paneer biryani”", { exact: true })).toBeVisible();

    const announcement = page.getByRole("status").filter({ hasText: "Genie: There is no paneer" });
    await live.send(others.slice(0, -1));
    await expect(page.getByText("There is no paneer biryani")).toBeVisible();
    await expect(announcement).toHaveCount(0);
    await live.send(others.slice(-1));
    await expect(announcement).toHaveCount(1);
    await expect(page.getByText("Look at your cart: The cart is empty")).toBeHidden();
    await page.getByText(/^4 steps in/).click();
    await expect(page.getByText("Look at your cart: The cart is empty")).toBeVisible();
    await expect(page.getByText("Why: Nothing on the menus matches.")).toBeVisible();
  });

  test("a sleeping server and a slow model are told apart from the first second", async ({ page }) => {
    const live = await liveStream(page);
    await openHome(page);
    await write(page, "paneer biryani");
    await expect(page.getByText("Reading your message…")).toBeVisible({ timeout: 1000 });
    await expect(page.getByText("Waking the kitchen…")).toBeVisible();
    await live.send(eventsOf("comparison").slice(0, 3));
    await expect(page.getByText("Waking the kitchen…")).toHaveCount(0);
    await expect(page.getByText("Still thinking…")).toBeVisible();
    await live.send(eventsOf("comparison").slice(3));
    await expect(page.getByText("There is no paneer biryani").first()).toBeVisible();
    await expect(page.getByText("Still thinking…")).toHaveCount(0);
  });

  test("a lost connection gets the answer later, and sends nothing twice", async ({ page }) => {
    const live = await liveStream(page);
    const { handlers, calls } = await openHome(page, [], {
      [`GET ${CHAT_PATH}`]: problem(502, "NO_ANSWER", ""),
    });
    await write(page, "paneer biryani");
    await live.send(eventsOf("comparison").slice(0, 3));
    await expect(page.getByText("Look at your cart: The cart is empty")).toBeVisible();
    await live.breakOff();
    // Genie goes on, so there is nothing that the user has to do.
    await expect(page.getByText("Still thinking…")).toBeVisible();
    await expect(page.getByRole("button", { name: "Send" })).toBeDisabled();
    const saved = savedUntil("comparison") as { body: object };
    handlers[`GET ${CHAT_PATH}`] = { body: { ...saved.body, messages: [], is_answering: true } };
    await expect(async () =>
      expect(calls.filter(({ name }) => name === `GET ${CHAT_PATH}`).length).toBeGreaterThan(1),
    ).toPass();
    await expect(bubble(page, "paneer biryani")).toBeVisible();
    handlers[`GET ${CHAT_PATH}`] = saved;
    await expect(page.getByRole("region", { name: "Dishes to choose from" })).toBeVisible();
    await expect(bubble(page, "paneer biryani")).toHaveCount(1);
    await expect(page.getByText("Still thinking…")).toHaveCount(0);
  });

  test("a message that was lost on the way can be sent again", async ({ page }) => {
    const live = await liveStream(page);
    await openHome(page, [], { [`GET ${CHAT_PATH}`]: savedUntil("comparison") });
    await write(page, "two dosas");
    await live.send(eventsOf("comparison").slice(0, 1));
    await expect(page.getByText("Working out what you would like…")).toBeVisible();
    await live.breakOff();
    await expect(page.getByText("This message got no answer.").first()).toBeVisible();
    await page.getByRole("button", { name: "Try again" }).click();
    await live.send(eventsOf("dishes"));
    await expect(page.getByRole("region", { name: /^Dishes of/ })).toBeVisible();
    await expect(bubble(page, "two dosas")).toHaveCount(1);
    await expect(page.getByText("This message got no answer.")).toHaveCount(0);
  });

  test("the first message fails without a connection", async ({ page }) => {
    const { handlers, sent } = await openHome(page, [], {
      "POST /api/chat": { status: 502, body: "<h1>Bad gateway</h1>" },
    });
    await write(page, "paneer biryani");
    await expect(page.getByText("This message got no answer.").first()).toBeVisible();
    handlers["POST /api/chat"] = answer("comparison");
    await page.getByRole("button", { name: "Try again" }).click();
    await expect(page.getByText("Cheapest, fastest")).toBeVisible();
    await expect(bubble(page, "paneer biryani")).toHaveCount(1);
    expect(sent()).toHaveLength(2);
  });

  test("a reloaded page shows the same chat, and it goes on", async ({ page }) => {
    const { handlers, sent } = await openHome(page, ["preview", "warning"]);
    await write(page, "2 Kadai Paneer");
    await expect(page.getByRole("button", { name: /^Confirm/ })).toBeVisible();
    handlers[`GET ${CHAT_PATH}`] = savedUntil("preview");
    handlers["GET /api/cart"] = { body: CART };
    await page.reload();
    await page.getByRole("button", { name: /^Confirm/ }).click();
    await expect(page.getByRole("button", { name: /^Order anyway/ })).toBeVisible();
    expect(sent()[1]).toMatchObject({ session_id: CHAT_PATH.replace("/api/chat/", "") });
  });

  test("a page that opens during an answer waits for it", async ({ page }) => {
    const saved = savedUntil("comparison") as { body: object };
    const { handlers } = await openChat(page, "comparison", {
      [`GET ${CHAT_PATH}`]: { body: { ...saved.body, is_answering: true } },
    });
    await expect(page.getByText("Still thinking…")).toBeVisible();
    await page.getByLabel("Message to Genie").fill("hello");
    await expect(page.getByRole("button", { name: "Send" })).toBeDisabled();
    handlers[`GET ${CHAT_PATH}`] = saved;
    await expect(page.getByRole("button", { name: "Send" })).toBeEnabled();
    await expect(page.getByText("Still thinking…")).toHaveCount(0);
  });

  test("the answer also arrives while the user looks at the account", async ({ page }) => {
    const live = await liveStream(page);
    await openHome(page);
    await write(page, "paneer biryani");
    await page.getByRole("link", { name: "Account" }).click();
    await expect(page.getByText("12 Lane 4, Kothrud, Pune")).toBeVisible();
    await live.send(eventsOf("comparison"));
    await page.getByRole("link", { name: "Home" }).click();
    await expect(page.getByText("Cheapest, fastest")).toBeVisible();
  });

  test("a new chat starts empty, also after a reload", async ({ page }) => {
    const { sent } = await openChat(page, "comparison", {
      "POST /api/chat": answer("comparison"),
    });
    await page.getByRole("button", { name: "New chat" }).click();
    await expect(page.getByRole("heading", HELLO)).toBeVisible();
    await page.reload();
    await expect(page.getByRole("heading", HELLO)).toBeVisible();
    await write(page, "paneer biryani");
    await expect(page.getByText("Cheapest, fastest")).toBeVisible();
    expect(sent()).toEqual([{ message: "paneer biryani", session_id: null }]);
  });

  test("the first message after New chat does not go to the old one", async ({ page }) => {
    const { sent } = await openChat(page, "comparison", {
      "POST /api/chat": answer("comparison"),
    });
    await page.getByRole("button", { name: "New chat" }).click();
    await write(page, "paneer biryani");
    await expect(page.getByText("Cheapest, fastest")).toBeVisible();
    expect(sent()).toEqual([{ message: "paneer biryani", session_id: null }]);
  });

  test("a chat that belongs to someone else is forgotten", async ({ page }) => {
    await returning(page, { withChat: true });
    await playApi(page, {
      ...SIGNED_IN,
      [`GET ${CHAT_PATH}`]: problem(404, "NOT_FOUND", "There is no such conversation."),
    });
    await page.goto("/");
    await expect(page.getByRole("heading", HELLO)).toBeVisible();
    expect(await page.evaluate(() => localStorage.getItem("twiggy-chat"))).toBeNull();
  });

  test("signing out forgets the chat on this device", async ({ page }) => {
    await openChat(page, "comparison", { "POST /api/auth/logout": { status: 204 } });
    await page.getByRole("link", { name: "Account" }).click();
    await page.getByRole("button", { name: "Sign out" }).click();
    await expect(page).toHaveURL("/");
    expect(await page.evaluate(() => localStorage.getItem("twiggy-chat"))).toBeNull();
  });

  test("a session that ends during the chat leads to login and back", async ({ page }) => {
    const { handlers } = await openChat(page, "comparison", {
      "POST /api/chat": () => {
        handlers["GET /api/me"] = SIGNED_OUT;
        return SIGNED_OUT;
      },
      "POST /api/auth/login": () => {
        handlers["GET /api/me"] = { body: ACCOUNT };
        return { status: 204 };
      },
    });
    await write(page, "the first one");
    await expect(page.getByText("Your session has ended.")).toBeVisible();
    await page.getByLabel("Email").fill("asha@example.com");
    await page.getByLabel("Password", { exact: true }).fill("a long password");
    await page.keyboard.press("Enter");
    await expect(page.getByText("Cheapest, fastest")).toBeVisible();
  });

  test("the dishes that Genie offers say which allergens they have", async ({ page }) => {
    await openHome(page, ["comparison"]);
    await write(page, "paneer biryani");
    const cards = page.getByRole("region", { name: "Dishes to choose from" });
    await expect(cards.getByText(/^Contains .*dairy/).first()).toBeVisible();
  });

  test("the end of the day says what still works", async ({ page }) => {
    const text = "That is all Genie can answer for you today. The menus still work.";
    await openHome(page, [], { "POST /api/chat": problem(429, "DAILY_LIMIT", text) });
    await write(page, "paneer biryani");
    await expect(page.getByRole("list", { name: "Conversation" }).getByText(text)).toBeVisible();
  });

  test("too many messages count down", async ({ page }) => {
    const { handlers, sent } = await openHome(page, [], {
      "POST /api/chat": {
        ...problem(429, "RATE_LIMITED", "Too many requests."),
        headers: { "Retry-After": "2" },
      },
    });
    await write(page, "paneer biryani");
    await expect(page.getByRole("button", { name: /Try again in \d s/ })).toBeDisabled();
    await write(page, "hello");
    expect(sent()).toHaveLength(1);
    handlers["POST /api/chat"] = answer("comparison");
    await page.getByRole("button", { name: "Try again", exact: true }).click();
    await expect(page.getByText("Cheapest, fastest")).toBeVisible();
  });
});

test.describe("writing", () => {
  test("a double tap sends one message", async ({ page }) => {
    const { sent } = await openHome(page, [], {
      "POST /api/chat": { ...answer("comparison"), delay: 300 },
    });
    await page
      .getByRole("button", { name: "Idli sambar for breakfast" })
      .evaluate((button: HTMLButtonElement) => {
        button.click();
        button.click();
      });
    await expect(page.getByText("Cheapest, fastest")).toBeVisible();
    expect(sent()).toHaveLength(1);
  });

  test("Enter sends, Shift+Enter makes a line, and a composed word is not cut", async ({
    page,
  }) => {
    const { sent } = await openHome(page, ["comparison"]);
    const field = page.getByLabel("Message to Genie");
    await field.fill("  a dosa");
    await field.dispatchEvent("keydown", { key: "Enter", isComposing: true });
    await page.keyboard.press("Shift+Enter");
    await field.pressSequentially("and चाय ");
    expect(sent()).toHaveLength(0);
    await page.keyboard.press("Enter");
    await expect(page.getByText("Cheapest, fastest")).toBeVisible();
    expect(sent()).toMatchObject([{ message: "a dosa\nand चाय" }]);
    await expect(field).toHaveValue("");
  });

  test("a message can be too long, and nothing is cut off silently", async ({ page }) => {
    const { sent } = await openHome(page, ["comparison"]);
    await write(page, "x".repeat(1003));
    await expect(page.getByText("That is 3 characters too long.")).toBeVisible();
    await expect(page.getByLabel("Message to Genie")).toHaveValue("x".repeat(1003));
    expect(sent()).toHaveLength(0);
    await write(page, "   ");
    expect(sent()).toHaveLength(0);
    await write(page, "x".repeat(1000));
    await expect(page.getByText("Cheapest, fastest")).toBeVisible();
  });
});

test.describe("the cart", () => {
  test("quick taps are all counted, and the last number wins", async ({ page }) => {
    const { calls } = await openHome(page, [], {
      "GET /api/cart": { body: CART },
      "POST /api/cart/items": (request) => ({
        body: withQuantity((request.postDataJSON() as { quantity: number }).quantity),
        delay: 200,
      }),
    });
    const panel = page.getByRole("complementary", { name: "Your cart" });
    const more = panel.getByRole("button", { name: "One more" });
    for (let tap = 0; tap < 3; tap += 1) await more.click();
    await expect(panel.getByRole("group").getByText("5", { exact: true })).toBeVisible();
    await expect(panel.getByText("₹1,140")).toBeVisible();
    const saved = bodies(calls, "POST /api/cart/items");
    expect(saved.length).toBeLessThan(4);
    expect(saved.at(-1)).toEqual({ dish_id: LINE.dish_id, quantity: 5, mode: "set" });
  });

  test("Genie only gets the message once the cart is saved", async ({ page }) => {
    const { calls } = await openHome(page, ["preview"], {
      "GET /api/cart": { body: CART },
      "POST /api/cart/items": { body: withQuantity(3), delay: 400 },
    });
    const panel = page.getByRole("complementary", { name: "Your cart" });
    await panel.getByRole("button", { name: "One more" }).click();
    await write(page, "order that");
    await expect(bubble(page, "order that")).toBeVisible();
    expect(bodies(calls, "POST /api/chat")).toHaveLength(0);
    await expect.poll(() => bodies(calls, "POST /api/chat").length).toBe(1);
  });

  test("a change that is refused is taken back, with the reason", async ({ page }) => {
    await openHome(page, [], {
      "GET /api/cart": { body: CART },
      "POST /api/cart/items": problem(
        409,
        "RESTAURANT_CLOSED",
        "The restaurant is closed.",
        "Search again.",
      ),
    });
    const panel = page.getByRole("complementary", { name: "Your cart" });
    await panel.getByRole("button", { name: "One more" }).click();
    await expect(panel.getByRole("alert")).toHaveText("The restaurant is closed.");
    await expect(panel.getByRole("group").getByText("2", { exact: true })).toBeVisible();
  });

  test("a dish that is no longer allowed says why, and can be taken out", async ({ page }) => {
    const message = "Contains dairy, which the user is allergic to.";
    const blocked = { ...LINE, quantity: 1, blocked_reasons: [{ code: "ALLERGEN", message }] };
    const { calls } = await openHome(page, [], {
      "GET /api/cart": { body: { ...CART, items: [blocked] } },
      "POST /api/cart/items": { body: EMPTY_CART },
    });
    const panel = page.getByRole("complementary", { name: "Your cart" });
    await expect(panel.getByText("which you are allergic to.")).toBeVisible();
    await panel.getByRole("button", { name: `Remove ${LINE.name}` }).click();
    await expect(panel.getByText("Nothing here yet.")).toBeVisible();
    expect(bodies(calls, "POST /api/cart/items")).toEqual([
      { dish_id: LINE.dish_id, quantity: 0, mode: "set" },
    ]);
    expect(
      await page.evaluate(() => document.activeElement?.closest("aside") !== null),
      "the focus stays in the cart",
    ).toBe(true);
  });

  test("a dish of another restaurant asks before it empties the cart", async ({ page }) => {
    const { calls } = await openChat(page, "comparison", {
      "POST /api/cart/items": (request) =>
        (request.postDataJSON() as { replace_cart: boolean }).replace_cart
          ? { body: { ...CART, items: [{ ...LINE, dish_id: "D1462", quantity: 1 }] } }
          : problem(409, "CART_RESTAURANT_CONFLICT", "The cart has…", "Ask the user whether…"),
    });
    const add = page.getByRole("button", { name: "Add Chilli Paneer (Combo)" });
    await add.click();
    const question = page.getByRole("alert").filter({ hasText: "Your cart has dishes from" });
    await expect(question).toContainText("Masala Kitchen 17");
    await question.getByRole("button", { name: "Keep my cart" }).click();
    await expect(question).toHaveCount(0);
    await add.click();
    await question.getByRole("button", { name: "Start a new cart" }).click();
    await expect(page.getByRole("group", { name: "How many Chilli Paneer (Combo)" })).toBeVisible();
    expect(bodies(calls, "POST /api/cart/items")).toMatchObject([
      { replace_cart: false },
      { replace_cart: false },
      { replace_cart: true },
    ]);
  });

  /** The comparison, with its first dish as Genie's pick. */
  const picked = () =>
    eventsOf("comparison").map((event) =>
      event.event === "comparison"
        ? {
            ...event,
            data: { rows: event.data.rows.map((row, index) => ({ ...row, is_pick: index === 0 })) },
          }
        : event,
    );

  test("another dish can replace the pick, and the new order is shown", async ({ page }) => {
    const [first, second] = eventsOf("comparison").flatMap((event) =>
      event.event === "comparison" ? event.data.rows.map(({ dish }) => dish) : [],
    );
    const holds = (dish: { id: string; name: string }): Cart => ({
      ...CART,
      items: [{ ...LINE, dish_id: dish.id, name: dish.name }],
    });
    const api = await openHome(page, [], {
      "POST /api/chat": () => {
        api.handlers["GET /api/cart"] = { body: holds(first!) };
        return { body: sse(picked()), headers: { "Content-Type": "text/event-stream" } };
      },
      "POST /api/cart/items": () => {
        api.handlers["GET /api/cart"] = { body: holds(second!) };
        api.handlers["POST /api/chat"] = answer("preview");
        return { body: holds(second!) };
      },
    });
    await write(page, "something light");
    const card = page.getByRole("region", { name: "Dishes to choose from" });
    await expect(card.getByRole("listitem").filter({ hasText: "Genie’s pick" })).toContainText(
      first!.name,
    );
    await expect(card.getByText("Genie’s pick")).toHaveCount(1);
    await card.getByRole("button", { name: `Take ${second!.name} instead` }).click();
    await expect(bubble(page, "Show my order")).toBeVisible();
    // As many as there were of the pick.
    expect(bodies(api.calls, "POST /api/cart/items")).toEqual([
      { dish_id: second!.id, replace_cart: true, quantity: LINE.quantity },
    ]);
  });

  test("a change by another assistant shows when the user comes back", async ({ page }) => {
    const { handlers } = await openHome(page);
    const panel = page.getByRole("complementary", { name: "Your cart" });
    await expect(panel.getByText("Nothing here yet.")).toBeVisible();
    handlers["GET /api/cart"] = { body: CART };
    await page.evaluate(() => document.dispatchEvent(new Event("visibilitychange")));
    await expect(panel.getByText("Masala Kitchen 17")).toBeVisible();
  });

  test("the cart loads again when the connection is back", async ({ page }) => {
    await openHome(page, [], { "GET /api/cart": { body: CART } });
    const panel = page.getByRole("complementary", { name: "Your cart" });
    await expect(panel.getByText("Masala Kitchen 17")).toBeVisible();
    let tries = 0;
    await page.route("**/api/cart", (route) => ((tries += 1), route.abort()));
    // A phone that wakes up looks at once, often before its network is there.
    await page.evaluate(() => document.dispatchEvent(new Event("visibilitychange")));
    await expect.poll(() => tries).toBeGreaterThan(1);
    // What was there is still there, and nobody hears about the network.
    await expect(panel.getByText("Masala Kitchen 17")).toBeVisible();
    await expect(page.getByText(/not answering|offline|connection/i)).toHaveCount(0);
    await page.unroute("**/api/cart");
    await playApi(page, { "GET /api/cart": { body: withQuantity(3) } });
    await expect(panel.getByRole("group", { name: /^How many/ })).toContainText("3");
  });

  test("an older answer never replaces a newer one", async ({ page }) => {
    const { handlers } = await openHome(page, [], {
      "GET /api/cart": { body: CART },
      "POST /api/cart/items": { body: withQuantity(3) },
    });
    const panel = page.getByRole("complementary", { name: "Your cart" });
    await expect(panel.getByText("₹456", { exact: true })).toBeVisible();
    handlers["GET /api/cart"] = { body: CART, delay: 600 };
    await page.evaluate(() => document.dispatchEvent(new Event("visibilitychange")));
    await panel.getByRole("button", { name: "One more" }).click();
    await expect(panel.getByText("₹684")).toBeVisible();
    await page.waitForTimeout(900);
    await expect(panel.getByText("₹684")).toBeVisible();
  });

  test.describe("on a phone", () => {
    test.use({ viewport: { width: 375, height: 700 }, hasTouch: true });

    test("the sheet keeps the focus and gives it back", async ({ page }) => {
      await openHome(page, [], { "GET /api/cart": { body: CART } });
      const bar = page.getByRole("button", { name: "2 items, ₹456 View cart" });
      await bar.focus();
      await page.keyboard.press("Enter");
      const sheet = page.getByRole("dialog", { name: "Your cart" });
      await expect(sheet.getByRole("link", { name: "Checkout" })).toBeVisible();
      for (let press = 0; press < 8; press += 1) {
        await page.keyboard.press("Tab");
        expect(
          await page.evaluate(() => document.activeElement?.closest("[role=dialog]") !== null),
        ).toBe(true);
      }
      await page.keyboard.press("Escape");
      await expect(sheet).toHaveCount(0);
      await expect(bar).toBeFocused();
    });

    test("Checkout closes the sheet and leaves a page that scrolls", async ({ page }) => {
      await openHome(page, [], { "GET /api/cart": { body: CART } });
      await page.getByRole("button", { name: "View cart" }).tap();
      await page.getByRole("link", { name: "Checkout" }).tap();
      await expect(page).toHaveURL("/checkout");
      await expect(page.getByRole("dialog")).toHaveCount(0);
      await expect(page.getByRole("button", { name: "View cart" })).toHaveCount(0);
      const review = page.getByRole("button", { name: /^Review order/ });
      await expect(review).toBeVisible();
      await page.mouse.wheel(0, 5000);
      await expect(review).toBeInViewport({ ratio: 1 });
    });

    test("a long answer shows from its start, and an order to its button", async ({ page }) => {
      await openHome(page, ["comparison", "dishes", "preview"]);
      await write(page, "paneer biryani");
      await expect(page.getByText("Cheapest, fastest")).toBeAttached();
      await write(page, "any paneer under 100?");
      await expect(page.getByRole("region", { name: /^Dishes of/ })).toBeAttached();
      await expect(bubble(page, "any paneer under 100?")).toBeInViewport({ ratio: 1 });
      await write(page, "the first one");
      await expect(page.getByRole("button", { name: /^Confirm/ })).toBeInViewport({ ratio: 1 });
    });

    test("nobody who has scrolled up is pulled down again", async ({ page }) => {
      const live = await liveStream(page);
      await openChat(page, "dishes");
      await write(page, "paneer biryani");
      const [started, ...others] = eventsOf("comparison");
      await live.send([started!]);
      await expect(page.getByText("Working out what you would like…")).toBeInViewport();
      await page.evaluate(() => window.scrollTo({ top: 0 }));
      await expect.poll(() => page.evaluate(() => window.scrollY)).toBe(0);
      await live.send(others);
      await expect(page.getByText("Cheapest, fastest")).toHaveCount(2);
      expect(await page.evaluate(() => window.scrollY)).toBe(0);
    });

    test("the bar is above the message field, on every page", async ({ page }) => {
      await openHome(page, [], { "GET /api/cart": { body: CART } });
      const bar = page.getByRole("button", { name: "2 items, ₹456 View cart" });
      const top = async (name: string) => (await page.getByLabel(name).boundingBox())!.y;
      const { y, height } = (await bar.boundingBox())!;
      expect(y + height).toBeLessThan(await top("Message to Genie"));
      await page.getByRole("link", { name: "Account" }).tap();
      await expect(page.getByRole("heading", { name: "Account", exact: true })).toBeVisible();
      await expect(bar).toBeInViewport({ ratio: 1 });
      await bar.tap();
      await expect(page.getByRole("dialog", { name: "Your cart" })).toBeVisible();
    });

    test("the bar never lies on top of the account page", async ({ page }) => {
      await openHome(page, [], { "GET /api/cart": { body: CART } });
      await page.getByRole("link", { name: "Account" }).tap();
      const bar = page.getByRole("button", { name: "View cart" });
      await expect(bar).toBeInViewport({ ratio: 1 });
      // Next to and around the bar there is the page's own colour, and never half a heading.
      const around = () =>
        bar.evaluate((button) => {
          const { top, bottom, left, right } = button.getBoundingClientRect();
          const strip = button.closest(".sticky")!;
          const points = [[left - 6, top + 9], [right + 6, bottom - 9], [left + 9, top - 4], [left + 9, bottom + 6]];
          return points.every(([x, y]) => strip.contains(document.elementFromPoint(x!, y!)));
        });
      const color = await bar.evaluate(
        (button) => getComputedStyle(button.closest(".sticky")!).backgroundColor,
      );
      expect(color).not.toBe("rgba(0, 0, 0, 0)");
      for (const share of [0, 0.5, 1]) {
        await page.evaluate((part) => {
          const { scrollHeight, clientHeight } = document.documentElement;
          window.scrollTo(0, (scrollHeight - clientHeight) * part);
        }, share);
        expect(await around()).toBe(true);
      }
      // At the end of the page, the last button stands above the bar.
      const last = (await page.getByRole("button", { name: "Sign out" }).boundingBox())!;
      expect(last.y + last.height).toBeLessThan((await bar.boundingBox())!.y);
    });

    test("an emptied cart suggests something, and a tap asks Genie", async ({ page }) => {
      const { sent } = await openHome(page, ["comparison"], {
        "GET /api/cart": { body: withQuantity(1) },
        "POST /api/cart/items": { body: EMPTY_CART },
      });
      await page.getByRole("link", { name: "Account" }).tap();
      await page.getByRole("button", { name: "View cart" }).tap();
      const sheet = page.getByRole("dialog", { name: "Your cart" });
      await sheet.getByRole("button", { name: `Remove ${LINE.name}` }).tap();
      await sheet.getByRole("button", { name: "Something light under ₹300" }).tap();
      await expect(sheet).toHaveCount(0);
      await expect(page).toHaveURL("/");
      await expect(bubble(page, "Something light under ₹300")).toBeVisible();
      expect(sent()).toMatchObject([{ message: "Something light under ₹300" }]);
    });

    test("the message field asks for no passwords, cards or addresses", async ({ page }) => {
      await openHome(page);
      const field = page.getByLabel("Message to Genie");
      await expect(field).toHaveAttribute("autocomplete", "off");
      await expect(field).toHaveAttribute("inputmode", "text");
      await expect(field).toHaveAttribute("enterkeyhint", "send");
      await expect(field).not.toHaveAttribute("name");
    });

    test("a change is said for a moment, and not again on the next page", async ({ page }) => {
      const { handlers } = await openHome(page);
      const lookAgain = () =>
        page.evaluate(() => document.dispatchEvent(new Event("visibilitychange")));
      const note = page.getByText(`Added 2 x ${LINE.name}. Total ₹456`);
      handlers["GET /api/cart"] = { body: CART };
      await lookAgain();
      await expect(note).toBeInViewport();
      await page.getByRole("link", { name: "Account" }).tap();
      await expect(page.getByRole("heading", { name: "Account", exact: true })).toBeVisible();
      await expect(page.getByRole("button", { name: "View cart" })).toBeVisible();
      // At once: after a moment it would be gone anyway.
      expect(await note.count()).toBe(0);
      handlers["GET /api/cart"] = { body: withQuantity(3) };
      await lookAgain();
      const next = page.getByText(`Now 3 x ${LINE.name}. Total ₹684`);
      await expect(next).toBeVisible();
      await expect(next).toHaveCount(0, { timeout: 4000 });
    });

    test("a cart that was there before is no news", async ({ page }) => {
      await openHome(page, [], { "GET /api/cart": { body: CART } });
      await expect(page.getByRole("button", { name: "View cart" })).toBeVisible();
      expect(await page.getByText(/^Added/).count()).toBe(0);
    });

    test("the keyboard hides the tab bar (Android: the page gets shorter)", async ({ page }) => {
      await openHome(page, [], { "GET /api/cart": { body: CART } });
      const tabs = page.getByRole("navigation", { name: "Main" });
      const field = page.getByLabel("Message to Genie");
      await field.focus();
      await expect(tabs).toBeVisible();
      await page.setViewportSize({ width: 375, height: 500 });
      await expect(tabs).toBeHidden();
      await expect(field).toBeInViewport({ ratio: 1 });
      await expect(page.getByRole("button", { name: "View cart" })).toBeInViewport({ ratio: 1 });
      // The keyboard closes, and the field may keep the focus.
      await page.setViewportSize({ width: 375, height: 700 });
      await expect(tabs).toBeVisible();
      // A short window without typing is only a short window.
      await field.blur();
      await page.setViewportSize({ width: 375, height: 500 });
      await expect(tabs).toBeVisible();
    });

    test("the keyboard hides the tab bar (iPhone: it covers the page)", async ({ page }) => {
      await openHome(page, [], { "GET /api/cart": { body: CART } });
      const field = page.getByLabel("Message to Genie");
      const cover = (pixels: number) =>
        page.evaluate((covered) => {
          const visible = window.visualViewport!;
          Object.defineProperty(visible, "height", {
            configurable: true,
            get: () => window.innerHeight - covered,
          });
          visible.dispatchEvent(new Event("resize"));
        }, pixels);
      await field.focus();
      await cover(300);
      await expect(page.getByRole("navigation", { name: "Main" })).toBeHidden();
      const bottom = async () => {
        const { y, height } = (await field.boundingBox())!;
        return y + height;
      };
      await expect.poll(bottom).toBeLessThanOrEqual(400);
      expect(await bottom()).toBeGreaterThan(350);
      await cover(0);
      await expect(page.getByRole("navigation", { name: "Main" })).toBeVisible();
      await expect.poll(bottom).toBeGreaterThan(550);
    });

    test("the buttons in the sheet stay where they are", async ({ page }) => {
      // Seen in a real browser: the note about the budget moved "+" away, and a tap got lost.
      const message = "Total ₹684 exceeds the user's budget ₹500.";
      await openHome(page, [], {
        "GET /api/cart": { body: { ...CART, warnings: [] } },
        "POST /api/cart/items": (request) => ({
          body: {
            ...withQuantity((request.postDataJSON() as { quantity: number }).quantity),
            warnings: [{ code: "OVER_BUDGET", message }],
          },
        }),
      });
      await page.getByRole("button", { name: "View cart" }).tap();
      const sheet = page.getByRole("dialog");
      const more = sheet.getByRole("button", { name: "One more" });
      await expect(sheet.getByRole("link", { name: "Checkout" })).toBeVisible();
      await page.waitForTimeout(400);
      const before = await more.boundingBox();
      const { x, y, width, height } = before!;
      await page.touchscreen.tap(x + width / 2, y + height / 2);
      await expect(sheet.getByText("exceeds your budget ₹500")).toBeVisible();
      expect(await more.boundingBox()).toEqual(before);
      await page.touchscreen.tap(x + width / 2, y + height / 2);
      await expect(sheet.getByRole("group").getByText("4", { exact: true })).toBeVisible();
    });

    test("without dishes there is no bar", async ({ page }) => {
      await openHome(page);
      await expect(page.getByRole("button", { name: "View cart" })).toHaveCount(0);
    });
  });
});

test.describe("the language of the answers", () => {
  const PLACE = "twiggy-reply-language";
  const SAVE = "PUT /api/profile/reply-language";
  const demo = { "GET /api/me": { body: { ...ACCOUNT, is_demo: true } } };
  const stored = (page: Page) => page.evaluate((key) => localStorage.getItem(key), PLACE);

  test("is saved with the profile", async ({ page }) => {
    const { calls, handlers, sent } = await openHome(page, ["comparison"], {
      [SAVE]: () => {
        const profile = { ...ACCOUNT.profile, reply_language: "hinglish" };
        handlers["GET /api/me"] = { body: { ...ACCOUNT, profile } };
        return { status: 204 };
      },
    });
    const choice = page.getByLabel("Reply in");
    await expect(choice).toHaveValue("match");
    expect((await choice.boundingBox())!.height).toBeGreaterThanOrEqual(44);
    await choice.selectOption("Hinglish");
    await expect(choice).toBeEnabled();
    expect(bodies(calls, SAVE)).toEqual([{ reply_language: "hinglish" }]);
    expect(await stored(page)).toBeNull();
    await write(page, "paneer biryani");
    await expect.poll(sent).toEqual([{ message: "paneer biryani", session_id: null }]);
    await page.reload();
    await expect(choice).toHaveValue("hinglish");
  });

  test("goes back when it could not be saved", async ({ page }) => {
    await openHome(page, [], { [SAVE]: problem(503, "UNAVAILABLE", "Please try again.") });
    const choice = page.getByLabel("Reply in");
    await choice.selectOption("English");
    await expect(page.getByText("Please try again.")).toBeVisible();
    await expect(choice).toHaveValue("match");
  });

  test("stays in the browser for a demo account", async ({ page }) => {
    const { calls, sent } = await openHome(page, ["comparison"], {
      ...demo,
      "POST /api/auth/logout": { status: 204 },
    });
    await page.getByLabel("Reply in").selectOption("Hinglish");
    await write(page, "paneer biryani");
    await expect
      .poll(sent)
      .toEqual([{ message: "paneer biryani", session_id: null, reply_in: "hinglish" }]);
    await page.reload();
    await expect(page.getByLabel("Reply in")).toHaveValue("hinglish");
    expect(bodies(calls, SAVE)).toEqual([]);
    // The next person on this device chooses again.
    await page.getByRole("link", { name: "Account" }).click();
    await page.getByRole("button", { name: "Sign out" }).click();
    await expect(page).toHaveURL("/");
    expect(await stored(page)).toBeNull();
  });
});
