/** Every screen, on a phone and on a wide screen, in light and dark. */
import AxeBuilder from "@axe-core/playwright";
import { expect, test, type Page } from "@playwright/test";

import type { Group } from "../lib/api.ts";
import {
  ACCESS_KEY,
  ACCOUNT,
  answer,
  BLOCKED_ONLY,
  cancelled,
  CART,
  CART_WITH_OFFER,
  CHAT_PATH,
  delivered,
  eventsOf,
  GROUP_MENU,
  HOME_WITH_USUAL,
  homeAfterOrders,
  HOSTED,
  JOINED,
  liveStream,
  MENU,
  orderEvent,
  orderOf,
  placedAgo,
  PLACES,
  playApi,
  previewFor,
  problem,
  RATED_MENU,
  returning,
  savedUntil,
  type TurnName,
} from "./api.ts";

const SIGNED_IN = { "GET /api/me": { body: ACCOUNT } };

type Screen = {
  name: string;
  path: string;
  signedIn?: true;
  /** An earlier chat is open. */
  withChat?: true;
  /** What the API answers, besides who is signed in. */
  api?: Parameters<typeof playApi>[1];
  before?: (page: Page) => Promise<unknown>;
  open?: (page: Page) => Promise<void>;
};

/** The chat on the home page, opened again after this turn. */
function chatAfter(turn: TurnName, sees: string, more: Partial<Screen> = {}): Screen {
  return {
    name: `chat, ${turn}`,
    path: "/",
    signedIn: true,
    api: {
      // Asked anew by each test, because an order that is minutes old has moved on.
      [`GET ${CHAT_PATH}`]: () => savedUntil(turn),
      ...(["preview", "warning"].includes(turn) && { "GET /api/cart": { body: CART } }),
    },
    withChat: true,
    open: (page) => expect(page.getByText(sees).last()).toBeVisible(),
    ...more,
  };
}

/** A microphone that hums, so these tests need no special browser. */
const withMicrophone = (page: Page) =>
  page.addInitScript(() => {
    navigator.mediaDevices.getUserMedia = async () => {
      const context = new AudioContext();
      const hum = context.createOscillator();
      const microphone = context.createMediaStreamDestination();
      hum.connect(microphone);
      hum.start();
      await context.resume();
      // Otherwise the browser may throw it away while it still hums.
      Object.assign(window, { hum: [context, hum, microphone] });
      return microphone.stream;
    };
  });

async function speak(page: Page) {
  await page.getByRole("button", { name: "Speak your message" }).click();
  await expect(page.getByText(/^0:0[1-9] \/ 1:00$/)).toBeVisible();
}

async function dictate(page: Page) {
  await speak(page);
  await page.getByRole("button", { name: "Finish speaking" }).click();
  await expect(page.getByText("Check the text, then send it.")).toBeVisible();
}

const HEARD = { "POST /api/voice/transcribe": { body: { text: "Masala dosa under 300" } } };

const saved = (turn: TurnName) => (savedUntil(turn) as { body: object }).body;

const SCREENS: Screen[] = [
  { name: "landing", path: "/" },
  { name: "login", path: "/login" },
  {
    name: "login with errors",
    path: "/login",
    open: async (page) => {
      await page.getByRole("button", { name: "Log in", exact: true }).click();
      await expect(page.getByText("Enter your password.")).toBeVisible();
    },
  },
  {
    name: "sign-up",
    path: "/signup",
    open: (page) => expect(page.getByRole("button", { name: "Create account" })).toBeVisible(),
  },
  {
    name: "sign-up with errors",
    path: "/signup",
    open: async (page) => {
      await page.getByRole("radio", { name: "Jain" }).check();
      await page.getByLabel("City").selectOption("Pune");
      await page.getByLabel(/Budget/).fill("x");
      await page.getByRole("button", { name: "Create account" }).click();
      await expect(page.getByText("Enter whole rupees")).toBeVisible();
    },
  },
  {
    name: "home",
    path: "/",
    signedIn: true,
    open: (page) => expect(page.getByRole("list", { name: "Cuisines" })).toBeVisible(),
  },
  {
    name: "home, with a usual",
    path: "/",
    signedIn: true,
    api: { "GET /api/home": { body: HOME_WITH_USUAL } },
    open: (page) => expect(page.getByText("Your usual from")).toBeVisible(),
  },
  {
    name: "home, after an order",
    path: "/",
    signedIn: true,
    api: { "GET /api/home": { body: homeAfterOrders() } },
    open: async (page) => {
      await expect(page.getByRole("region", { name: "Order again" })).toBeVisible();
      await page.locator("label", { has: page.getByRole("radio", { name: "4 stars" }) }).click();
    },
  },
  {
    name: "home, without ideas",
    path: "/",
    signedIn: true,
    api: { "GET /api/home": problem(500, "INTERNAL", "Oops.") },
    open: (page) => expect(page.getByText("Something spicy, please").first()).toBeVisible(),
  },
  {
    name: "home, new year",
    path: "/",
    signedIn: true,
    before: (page) => page.clock.setFixedTime("2027-01-01T12:00:00+05:30"),
    open: async (page) => {
      await expect(page.getByText("Happy New Year!")).toBeVisible();
      await expect(page.getByRole("list", { name: "Cuisines" })).toBeVisible();
    },
  },
  {
    name: "explore",
    path: "/explore",
    signedIn: true,
    api: { "GET /api/restaurants": { body: PLACES } },
    open: (page) => expect(page.getByText("closed now")).toBeVisible(),
  },
  {
    name: "explore, filters",
    path: "/explore?query=dosa&max_price=299&min_rating=4.5&max_distance_km=5&jain_only=true",
    signedIn: true,
    api: { "GET /api/restaurants": { body: PLACES } },
    open: async (page) => {
      await page.getByRole("button", { name: "Filters", exact: true }).click();
      await expect(page.getByLabel("Delivery time")).toBeVisible();
      await expect(page.getByText("closed now")).toBeVisible();
    },
  },
  {
    name: "explore, only blocked dishes",
    path: "/explore?query=chicken",
    signedIn: true,
    api: { "GET /api/restaurants": { body: BLOCKED_ONLY } },
    open: (page) => expect(page.getByRole("button", { name: "Clear all" })).toBeVisible(),
  },
  {
    name: "explore, failed",
    path: "/explore",
    signedIn: true,
    api: { "GET /api/restaurants": problem(500, "INTERNAL", "Something went wrong.") },
    open: (page) => expect(page.getByRole("button", { name: "Try again" })).toBeVisible(),
  },
  {
    name: "menu",
    path: "/explore/r1",
    signedIn: true,
    api: { "GET /api/restaurants/r1/menu": { body: MENU } },
    open: (page) => page.getByText("1 dish does not fit your food rules").click(),
  },
  {
    name: "menu, with own ratings",
    path: "/explore/r1",
    signedIn: true,
    api: { "GET /api/restaurants/r1/menu": { body: RATED_MENU } },
    open: (page) => expect(page.getByText("You: 4.5 of 5")).toBeVisible(),
  },
  {
    name: "menu, closed",
    path: "/explore/r1",
    signedIn: true,
    api: {
      "GET /api/restaurants/r1/menu": {
        body: { ...MENU, warnings: [{ code: "RESTAURANT_CLOSED", message: "It is closed." }] },
      },
    },
    open: (page) => expect(page.getByText("Closed right now.")).toBeVisible(),
  },
  {
    name: "menu, unknown",
    path: "/explore/r9",
    signedIn: true,
    api: { "GET /api/restaurants/r9/menu": problem(404, "RESTAURANT_NOT_FOUND", "Unknown.") },
    open: (page) => expect(page.getByText("no such restaurant")).toBeVisible(),
  },
  {
    name: "menu, order with friends",
    path: "/explore/r1",
    signedIn: true,
    api: {
      "GET /api/restaurants/r1/menu": { body: MENU },
      "GET /api/groups/rules": { body: { text: HOSTED.rules_text } },
    },
    open: async (page) => {
      await page.getByRole("button", { name: "Order with friends" }).click();
      await expect(page.getByRole("button", { name: "Make the link" })).toBeVisible();
    },
  },
  { name: "join a group", path: "/join/example-code", signedIn: true },
  {
    name: "join a group, link over",
    path: "/join/example-code",
    signedIn: true,
    api: { "POST /api/groups/join": problem(404, "NOT_FOUND", "This link does not work.") },
    open: async (page) => {
      await page.getByRole("button", { name: "Join the group order" }).click();
      await expect(page.getByText("This link does not work.")).toBeVisible();
    },
  },
  ...(
    [
      ["host", HOSTED],
      ["friend", JOINED],
      ["host, closed", { ...HOSTED, status: "closed" }],
      ["friend, closed", { ...JOINED, status: "closed" }],
      ["friend, ordered", { ...JOINED, status: "ordered" }],
      ["friend, cancelled", { ...JOINED, status: "cancelled" }],
      ["host, expired", { ...HOSTED, status: "expired" }],
    ] as [string, Group][]
  ).map(([name, group]): Screen => ({
    name: `group, ${name}`,
    path: "/group/g1",
    signedIn: true,
    api: { "GET /api/groups/g1": { body: group }, "GET /api/groups/g1/menu": { body: GROUP_MENU } },
    open: async (page: Page) => {
      await expect(page.getByRole("region", { name: "What everybody has chosen" })).toBeVisible();
      if (group.status === "open") await page.getByText("1 dish does not fit").click();
    },
  })),
  {
    name: "group, unknown",
    path: "/group/g9",
    signedIn: true,
    api: { "GET /api/groups/g9": problem(404, "NOT_FOUND", "There is no such group order.") },
    open: (page) => expect(page.getByText("you are not part of it")).toBeVisible(),
  },
  {
    name: "orders, with a group order",
    path: "/orders",
    signedIn: true,
    api: {
      "GET /api/orders": { body: { orders: [], next_before: null } },
      "GET /api/groups": {
        body: [
          { id: "g1", restaurant: "Spice Corner 12", host_name: "Ravi", is_host: false, status: "open" },
        ],
      },
    },
    open: (page) => expect(page.getByText("Ravi invited you")).toBeVisible(),
  },
  chatAfter("comparison", "Cheapest"),
  chatAfter("dishes", "Top rated", {
    open: (page) =>
      expect(page.getByRole("region", { name: /^Dishes of/ })).toBeVisible(),
  }),
  chatAfter("preview", "Valid for"),
  chatAfter("warning", "Please check once more"),
  chatAfter("preview", "We talked about something else", {
    name: "chat, preview out of date",
    api: {
      [`GET ${CHAT_PATH}`]: { body: { ...saved("preview"), confirmation_id: null } },
      "GET /api/cart": { body: CART },
    },
  }),
  chatAfter("placed", "min left"),
  ...(
    [
      ["preview expired", "preview", "10:05", "This preview has expired"],
      ["order on its way", "placed", "03:20", "min left"],
      ["order delivered", "placed", "09:00", "Delivered"],
    ] as const
  ).map(([name, turn, later, sees]) =>
    chatAfter(turn, "", {
      name: `chat, ${name}`,
      before: (page) => page.clock.install(),
      open: async (page) => {
        await expect(page.getByRole("list", { name: "Conversation" })).toBeVisible();
        await page.clock.runFor(later);
        await expect(page.getByText(sees).first()).toBeVisible();
        await page.clock.resume();
      },
    }),
  ),
  chatAfter("comparison", "", {
    name: "chat, steps opened",
    open: async (page) => {
      await page.getByText("4 steps in").click();
      await page.getByText("Search for “paneer biryani”").first().click();
      await expect(page.getByText("search_restaurants").first()).toBeVisible();
    },
  }),
  {
    name: "chat, Genie works",
    path: "/",
    signedIn: true,
    open: async (page) => {
      const live = await streams.get(page)!;
      await page.getByRole("button", { name: "Idli sambar for breakfast" }).click();
      await live.send(eventsOf("comparison").slice(0, 4));
      await expect(page.getByText("Look at your cart: The cart is empty")).toBeVisible();
    },
    before: async (page) => {
      streams.set(page, liveStream(page));
      await streams.get(page);
    },
  },
  {
    name: "chat, failed",
    path: "/",
    signedIn: true,
    api: {
      "POST /api/chat": {
        ...problem(429, "RATE_LIMITED", "Too many requests.", "Try again in 42 seconds."),
        headers: { "Retry-After": "42" },
      },
    },
    open: async (page) => {
      await page.getByRole("button", { name: "Idli sambar for breakfast" }).click();
      await expect(page.getByRole("button", { name: /Try again in/ })).toBeVisible();
    },
  },
  {
    name: "cart",
    path: "/",
    signedIn: true,
    api: { "GET /api/cart": { body: CART } },
    open: async (page) => {
      const bar = page.getByRole("button", { name: "View cart" });
      const checkout = page.getByRole("link", { name: "Checkout" });
      await expect(checkout.or(bar).first()).toBeVisible();
      if (await bar.isVisible()) await bar.click();
      await expect(checkout).toBeVisible();
    },
  },
  {
    name: "checkout",
    path: "/checkout",
    signedIn: true,
    api: { "GET /api/cart": { body: CART } },
    open: (page) => expect(page.getByText("Phoenix Road")).toBeVisible(),
  },
  {
    name: "checkout, new address and offer in use",
    path: "/checkout",
    signedIn: true,
    api: { "GET /api/cart": { body: CART_WITH_OFFER } },
    open: async (page) => {
      await page.getByRole("button", { name: "Add an address" }).click();
      await page.getByRole("button", { name: "Save address" }).click();
      await expect(page.getByText("Choose your city.")).toBeVisible();
    },
  },
  {
    name: "checkout, nothing in the cart",
    path: "/checkout",
    signedIn: true,
    open: (page) => expect(page.getByText("Your cart is empty.")).toBeVisible(),
  },
  {
    name: "checkout, review",
    path: "/checkout",
    signedIn: true,
    api: {
      "GET /api/cart": { body: CART_WITH_OFFER },
      "POST /api/chat": () => answer(previewFor(CART_WITH_OFFER)),
    },
    open: async (page) => {
      await page.getByRole("button", { name: /^Review order/ }).click();
      await expect(page.getByRole("button", { name: /^Confirm/ })).toBeVisible();
    },
  },
  {
    name: "checkout, second question",
    path: "/checkout",
    signedIn: true,
    api: { "GET /api/cart": { body: CART }, "POST /api/chat": () => answer("warning") },
    open: async (page) => {
      await page.getByRole("button", { name: /^Review order/ }).click();
      await expect(page.getByRole("button", { name: /^Order anyway/ })).toBeVisible();
    },
  },
  {
    name: "account",
    path: "/account",
    signedIn: true,
    open: (page) => expect(page.getByText("Phoenix Road")).toBeVisible(),
  },
  {
    name: "account, edit details with an error",
    path: "/account",
    signedIn: true,
    open: async (page) => {
      await page.getByRole("button", { name: "Edit your details" }).click();
      await page.getByLabel("Phone").fill("12345");
      await page.getByRole("button", { name: "Save" }).click();
      await expect(page.getByText("mobile number with 10 digits")).toBeVisible();
    },
  },
  {
    name: "account, address form and questions",
    path: "/account",
    signedIn: true,
    open: async (page) => {
      await page.getByRole("button", { name: "Edit Home" }).click();
      await expect(page.getByLabel("Name of this address")).toHaveValue("Home");
      await page.getByRole("button", { name: "Delete Office" }).click();
      await page.getByRole("button", { name: "Delete my account" }).click();
      await expect(page.getByLabel("Your password")).toBeVisible();
    },
  },
  { name: "connect, signed out", path: "/account/connect" },
  {
    name: "connect, new key",
    path: "/account/connect",
    signedIn: true,
    api: {
      "GET /api/tokens": { body: [{ ...ACCESS_KEY, id: "k0", name: "Cursor" }] },
      "POST /api/tokens": { status: 201, body: ACCESS_KEY },
    },
    open: async (page) => {
      await page.getByLabel("Which assistant").fill("Claude");
      await page.getByRole("button", { name: "Create a key" }).click();
      await expect(page.getByText("You will not see it again")).toBeVisible();
    },
  },
  {
    name: "orders",
    path: "/orders",
    signedIn: true,
    api: {
      "GET /api/orders": {
        body: {
          orders: [
            placedAgo(30, { id: "ord_1" }),
            placedAgo(90_000, { id: "ord_2" }),
            cancelled(placedAgo(200_000, { id: "ord_3" })),
          ],
          next_before: "ord_3",
        },
      },
    },
    open: (page) => expect(page.getByRole("heading", { name: "Earlier" })).toBeVisible(),
  },
  {
    name: "orders, none yet",
    path: "/orders",
    signedIn: true,
    api: { "GET /api/orders": { body: { orders: [], next_before: null } } },
    open: (page) => expect(page.getByText("not ordered anything")).toBeVisible(),
  },
  ...(
    [
      ["placed", () => placedAgo(5), "Cancel order"],
      ["on its way", () => placedAgo(120), "can no longer be cancelled"],
      [
        "with an offer",
        () => placedAgo(120, { discount: 45, total: 411, offer_code: "TWIGGY059" }),
        "Discount (TWIGGY059)",
      ],
      ["cancelled", () => cancelled(placedAgo(60)), "Delivery address"],
    ] as const
  ).map(
    ([name, order, sees]): Screen => ({
      name: `order, ${name}`,
      path: "/orders/ord_1",
      signedIn: true,
      api: { "GET /api/orders/ord_1": () => ({ body: { ...order(), id: "ord_1" } }) },
      open: (page) => expect(page.getByText(sees)).toBeVisible(),
    }),
  ),
  {
    name: "order, asks before it cancels",
    path: "/orders/ord_1",
    signedIn: true,
    api: {
      "GET /api/orders/ord_1": () => ({ body: placedAgo(5, { id: "ord_1" }) }),
      "GET /api/orders/ord_1/events": problem(500, "INTERNAL", "Oops."),
    },
    open: async (page) => {
      await page.getByRole("button", { name: "Cancel order" }).click();
      await expect(page.getByRole("button", { name: "Yes, cancel it" })).toBeVisible();
      await expect(page.getByText("Live updates are paused.")).toBeVisible();
    },
  },
  {
    name: "order, rate it",
    path: "/orders/ord_1",
    signedIn: true,
    api: { "GET /api/orders/ord_1": { body: delivered({ id: "ord_1" }) } },
    open: async (page) => {
      await page.locator("label", { has: page.getByRole("radio", { name: "4 stars" }) }).click();
      await page.getByRole("button", { name: /^I liked/ }).first().click();
      await expect(page.getByRole("button", { name: "Save rating" })).toBeVisible();
    },
  },
  {
    name: "order, rated and again",
    path: "/orders/ord_1",
    signedIn: true,
    api: {
      "GET /api/orders/ord_1": {
        body: delivered({ id: "ord_1", rating: { stars: 4, dishes: { d_second: "down" } } }),
      },
      "POST /api/orders/ord_1/reorder": {
        body: {
          cart: CART,
          skipped: [
            { name: "Filter Coffee", reason: "Contains dairy, which the user is allergic to." },
          ],
        },
      },
    },
    open: async (page) => {
      await page.getByRole("button", { name: "Order again" }).click();
      await expect(page.getByRole("link", { name: "Go to checkout" })).toBeVisible();
    },
  },
  { name: "chat, speaking", path: "/", signedIn: true, before: withMicrophone, open: speak },
  {
    name: "chat, spoken text",
    path: "/",
    signedIn: true,
    api: HEARD,
    before: withMicrophone,
    open: dictate,
  },
  {
    name: "chat, answer to read out",
    path: "/",
    signedIn: true,
    api: {
      ...HEARD,
      "GET /api/cart": { body: CART },
      "POST /api/chat": () => answer("preview"),
      "POST /api/voice/speak": problem(503, "VOICE_UNAVAILABLE", "Not now."),
    },
    before: withMicrophone,
    open: async (page) => {
      await dictate(page);
      await page.getByRole("button", { name: "Send" }).click();
      await expect(page.getByText("Genie can’t read aloud right now.")).toBeVisible();
    },
  },
  chatAfter("placed", "How was your order?", {
    name: "chat, order has arrived",
    api: {
      [`GET ${CHAT_PATH}`]: savedUntil("placed"),
      [`GET /api/orders/${orderOf("placed").id}/events`]: orderEvent(
        delivered({ id: orderOf("placed").id }),
      ),
    },
  }),
  {
    name: "order, unknown",
    path: "/orders/ord_9",
    signedIn: true,
    api: { "GET /api/orders/ord_9": problem(404, "ORDER_NOT_FOUND", "There is no such order.") },
    open: (page) => expect(page.getByText("does not exist")).toBeVisible(),
  },
  { name: "not found", path: "/pizza" },
];

const streams = new WeakMap<Page, ReturnType<typeof liveStream>>();

for (const { size, viewport } of [
  { size: "phone", viewport: { width: 375, height: 812 } },
  { size: "small phone", viewport: { width: 360, height: 640 } },
  { size: "desktop", viewport: { width: 1280, height: 800 } },
]) {
  for (const colorScheme of ["light", "dark"] as const) {
    test.describe(`${size}, ${colorScheme}`, () => {
      test.use({ viewport, colorScheme });

      for (const { name, path, signedIn, withChat, api, before, open } of SCREENS) {
        test(name, async ({ page }) => {
          const errors: string[] = [];
          page.on("pageerror", (error) => errors.push(error.message));
          if (signedIn) await returning(page, { withChat });
          await before?.(page);
          await playApi(page, { ...(signedIn && SIGNED_IN), ...api });
          await page.goto(path);
          await open?.(page);
          // Not by role, because an open sheet hides the page behind it from screen readers.
          await expect(page.locator("h1")).toHaveCount(1);
          // Something that is still fading in has too little contrast.
          await page.evaluate(() =>
            Promise.all(
              document
                .getAnimations()
                .filter(({ effect }) => effect?.getComputedTiming().iterations !== Infinity)
                // One that was called off is over as well.
                .map(({ finished }) => finished.catch(() => {})),
            ),
          );
          if (process.env.SCREENSHOTS) {
            const file = `${process.env.SCREENSHOTS}/${name}-${size}-${colorScheme}.png`;
            await page.screenshot({ path: file, fullPage: true });
          }

          const { violations } = await new AxeBuilder({ page }).analyze();
          expect(violations.map(({ id, nodes }) => [id, nodes.map((n) => n.html)])).toEqual([]);

          const [content, screen] = await page.evaluate(() => [
            document.documentElement.scrollWidth,
            document.documentElement.clientWidth,
          ]);
          expect(content, "the page scrolls sideways").toBeLessThanOrEqual(screen!);
          expect(await tooSmall(page), "smaller than 44 px").toEqual([]);
          // An iPhone draws its own ones as dark squares in dark mode.
          const drawnByTheBrowser = await page
            .locator("input[type=checkbox], input[type=radio]")
            .evaluateAll((boxes) => boxes.filter((b) => getComputedStyle(b).appearance !== "none"));
          expect(drawnByTheBrowser).toHaveLength(0);
          expect(errors).toEqual([]);
        });
      }
    });
  }
}

/** Everything that can be tapped and is lower than 44 px. The tile around a radio button counts. */
async function tooSmall(page: Page): Promise<string[]> {
  return page.locator("a, button, input, select, textarea, summary").evaluateAll((elements) =>
    elements
      .map((element) => element.closest("label") ?? element)
      // A link can cover the whole card around it.
      .map((element) => {
        const isStretched = getComputedStyle(element, "::after").position === "absolute";
        return (isStretched && element.closest(".relative")) || element;
      })
      .filter((element) => {
        const { width, height } = element.getBoundingClientRect();
        // The skip link has no size until it gets the focus.
        return width > 1 && height > 0 && height < 44;
      })
      .map((element) => element.outerHTML.slice(0, 120)),
  );
}
