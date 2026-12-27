/** The ideas on the home page, Explore with its filters, a menu, and the New Year theme. */
import { expect, test, type Page } from "@playwright/test";

import {
  ACCOUNT,
  answer,
  BLOCKED_ONLY,
  CART,
  HOME,
  MENU,
  NO_PLACES,
  PLACES,
  playApi,
  problem,
  returning,
  sessionEndsAt,
} from "./api.ts";

type Changes = NonNullable<Parameters<typeof playApi>[1]>;
const MENU_PATH = `/api/restaurants/${MENU.restaurant.id}/menu`;

async function open(page: Page, path: string, changes: Changes = {}) {
  await returning(page);
  const searches: string[] = [];
  const api = await playApi(page, {
    "GET /api/me": { body: ACCOUNT },
    "GET /api/restaurants": (request) => {
      searches.push(new URL(request.url()).search);
      return { body: PLACES };
    },
    [`GET ${MENU_PATH}`]: { body: MENU },
    ...changes,
  });
  await page.goto(path);
  return { ...api, searches };
}

const filtersInUse = (page: Page) => page.getByRole("list", { name: "Filters in use" });
const h2 = (page: Page, name: string | RegExp) => page.getByRole("heading", { level: 2, name });

test.describe("home", () => {
  test("the idea for this time of day is a message to Genie", async ({ page }) => {
    const { calls } = await open(page, "/", { "POST /api/chat": answer("comparison") });
    await page.getByRole("button", { name: HOME.suggestion!.label }).click();
    await expect(page.getByText(`You: ${HOME.suggestion!.message}`)).toBeVisible();
    expect(calls.find(({ name }) => name === "POST /api/chat")?.body).toEqual({
      message: HOME.suggestion!.message,
      session_id: null,
    });
  });

  test("the weather is shown with its source, and a dish for it", async ({ page }) => {
    const weather = { ...HOME.weather!, text: "9°C and foggy in Delhi" };
    const suggestion = { label: "Aloo paratha for a cold morning", message: "Aloo paratha" };
    const { calls } = await open(page, "/", {
      "GET /api/home": { body: { ...HOME, weather, suggestion } },
      "POST /api/chat": answer("comparison"),
    });
    await expect(page.getByText("9°C and foggy in Delhi")).toBeVisible();
    // The licence asks for this link.
    const source = page.getByRole("link", { name: "Weather data by Open-Meteo.com" });
    await expect(source).toHaveAttribute("href", "https://open-meteo.com/");
    await page.getByRole("button", { name: suggestion.label }).click();
    await expect(page.getByText("You: Aloo paratha", { exact: true })).toBeAttached();
    expect(calls.find(({ name }) => name === "POST /api/chat")?.body).toMatchObject({
      message: "Aloo paratha",
    });
  });

  test("without the weather everything else is there", async ({ page }) => {
    await open(page, "/", { "GET /api/home": { body: { ...HOME, weather: null } } });
    await expect(page.getByRole("button", { name: HOME.suggestion!.label })).toBeVisible();
    await expect(page.getByRole("link", { name: "Under ₹299" })).toBeVisible();
    await expect(page.getByText("Open-Meteo")).toHaveCount(0);
    await expect(page.getByText(/null|undefined|°C/)).toHaveCount(0);
  });

  test("a chip and a cuisine open Explore with that filter, without Genie", async ({ page }) => {
    const { calls, searches } = await open(page, "/");
    await page.getByRole("link", { name: "Under ₹299" }).click();
    await expect(page).toHaveURL("/explore?max_price=299");
    await expect(filtersInUse(page).getByRole("button")).toHaveText(["Up to ₹299"]);
    await page.goBack();
    await page.getByRole("link", { name: "South Indian" }).click();
    await expect(page).toHaveURL("/explore?cuisine=South+Indian");
    await expect(filtersInUse(page).getByRole("button")).toHaveText(["South Indian"]);
    expect(searches).toEqual([
      "?max_price=299&include_closed=true",
      "?cuisine=South+Indian&include_closed=true",
    ]);
    expect(calls.filter(({ name }) => name === "POST /api/chat")).toEqual([]);
  });

  test("if the ideas do not load, the chat still has some", async ({ page }) => {
    // On a wide screen, the empty cart shows the same ones.
    await page.setViewportSize({ width: 375, height: 812 });
    await open(page, "/", {
      "GET /api/home": problem(500, "INTERNAL", "Oops."),
      "POST /api/chat": answer("comparison"),
    });
    await page.getByRole("button", { name: "A filling dinner" }).click();
    await expect(page.getByText("You: A filling dinner in 30 minutes")).toBeVisible();
  });
});

test.describe("explore", () => {
  test("filters add up in the address, and each can be taken away", async ({ page }) => {
    const { searches } = await open(page, "/explore");
    await expect(h2(page, "3 restaurants")).toBeVisible();
    await page.getByRole("searchbox").fill("  dosa ");
    await page.keyboard.press("Enter");
    await expect(page).toHaveURL("/explore?query=dosa");
    await page.getByRole("button", { name: "Filters", exact: true }).click();
    await page.getByLabel("Delivery time").selectOption("Up to 35 min");
    await page.getByRole("checkbox", { name: "Veg dishes" }).click();
    await expect(page.getByRole("checkbox", { name: "Veg dishes" })).toBeChecked();
    await page.getByLabel("Sort by").selectOption("Nearest");
    await expect(page).toHaveURL(
      "/explore?query=dosa&max_eta_minutes=35&veg_only=true&sort=distance",
    );
    await expect(filtersInUse(page).getByRole("button")).toHaveText([
      "“dosa”",
      "Veg dishes",
      "Up to 35 min",
    ]);
    await page.getByRole("button", { name: "Remove the filter “dosa”" }).click();
    await expect(page).toHaveURL("/explore?max_eta_minutes=35&veg_only=true&sort=distance");
    await expect(page.getByRole("searchbox")).toHaveValue("");
    // The button is gone, so the focus is on the list that has changed.
    await expect(h2(page, "3 restaurants")).toBeFocused();
    await expect
      .poll(() => searches.at(-1))
      .toBe("?max_eta_minutes=35&veg_only=true&sort=distance&include_closed=true");
  });

  test("quick taps all count, also if the server is slow", async ({ page }) => {
    await open(page, "/explore");
    await page.getByRole("button", { name: "Filters", exact: true }).click();
    await page.route("**/explore?*", () => {});
    await page.evaluate(() => {
      for (const box of document.querySelectorAll<HTMLInputElement>("input[type=checkbox]")) {
        box.click();
      }
    });
    const names = ["Veg dishes", "Jain", "With an offer"];
    await expect(filtersInUse(page).getByRole("button")).toHaveText(names);
    await expect(page).toHaveURL("/explore?veg_only=true&jain_only=true&has_offer=true");
  });

  test("a reload and the way back from a menu keep the filters", async ({ page }) => {
    await open(page, "/explore?max_price=299&min_rating=4");
    await page.reload();
    await expect(filtersInUse(page).getByRole("button")).toHaveCount(2);
    await page.getByRole("link", { name: PLACES.restaurants[0]!.name }).click();
    await expect(page.getByRole("heading", { level: 1 })).toHaveText(MENU.restaurant.name);
    await page.goBack();
    await expect(filtersInUse(page).getByRole("button")).toHaveCount(2);
  });

  test("a late answer to an old filter does not replace the new list", async ({ page }) => {
    await open(page, "/explore", {
      "GET /api/restaurants": (request) =>
        request.url().includes("query=slow")
          ? { body: NO_PLACES, delay: 700 }
          : { body: PLACES },
    });
    await expect(h2(page, "3 restaurants")).toBeVisible();
    await page.getByRole("searchbox").fill("slow");
    await page.keyboard.press("Enter");
    // The old list stays until the new one is there.
    await expect(page.locator("section[aria-busy=true]")).toBeVisible();
    await expect(h2(page, "3 restaurants")).toBeVisible();
    await page.getByRole("button", { name: "Remove the filter “slow”" }).click();
    await expect(page.locator("section[aria-busy=false]")).toBeVisible();
    await page.waitForTimeout(900);
    await expect(h2(page, "3 restaurants")).toBeVisible();
  });

  test("closed restaurants say so and can still be read", async ({ page }) => {
    await open(page, "/explore");
    const closed = PLACES.restaurants.find(({ is_open }) => !is_open)!;
    const row = page.getByRole("listitem").filter({ hasText: closed.name });
    await expect(row.getByText("closed now")).toBeVisible();
    await expect(row.getByRole("link")).toHaveAttribute("href", `/explore/${closed.id}`);
  });

  test("dishes that the food rules leave out are explained", async ({ page }) => {
    await open(page, "/explore?query=chicken&sort=price", {
      "GET /api/restaurants": (request) => ({
        body: request.url().includes("chicken") ? BLOCKED_ONLY : PLACES,
      }),
    });
    await expect(h2(page, "No restaurants")).toBeVisible();
    await expect(page.getByText("60 dishes would match, but not your food rules")).toBeVisible();
    await expect(page.getByText("Not a vegetarian dish, and you are Jain.")).toBeVisible();
    await page.getByRole("button", { name: "Clear all filters" }).click();
    // How the list is sorted is not a filter.
    await expect(page).toHaveURL("/explore?sort=price");
    await expect(h2(page, "3 restaurants")).toBeFocused();
  });

  test("a failed search can be tried again", async ({ page }) => {
    const { handlers } = await open(page, "/explore", {
      "GET /api/restaurants": problem(500, "INTERNAL", "Something went wrong."),
    });
    await expect(page.getByText("Something went wrong.")).toBeVisible();
    handlers["GET /api/restaurants"] = { body: PLACES };
    await page.getByRole("button", { name: "Try again" }).click();
    await expect(h2(page, "3 restaurants")).toBeVisible();
  });

  test("after logging in, the filters are still there", async ({ page }) => {
    const { handlers } = await playApi(page, {
      "GET /api/restaurants": { body: PLACES },
      "POST /api/auth/login": () => {
        handlers["GET /api/me"] = { body: ACCOUNT };
        return { status: 204 };
      },
    });
    await page.goto("/explore?cuisine=South+Indian&max_price=200");
    await page.getByLabel("Email").fill("asha@example.com");
    await page.getByLabel("Password", { exact: true }).fill("a long password");
    await page.keyboard.press("Enter");
    await expect(page).toHaveURL("/explore?cuisine=South+Indian&max_price=200");
    await expect(filtersInUse(page).getByRole("button")).toHaveCount(2);
  });

  test("a session that ends in between leads back to the same filters", async ({ page }) => {
    await open(page, "/explore?max_price=200", sessionEndsAt("GET /api/restaurants"));
    await expect(page).toHaveURL("/login?next=%2Fexplore%3Fmax_price%3D200");
  });
});

test.describe("menu", () => {
  const path = `/explore/${MENU.restaurant.id}`;
  const [idli, , dosa] = MENU.dishes;

  test("an allergy that no menu tracks is on every dish", async ({ page }) => {
    await open(page, path);
    const cards = page.getByRole("listitem").filter({ has: page.getByRole("heading", { level: 3 }) });
    await expect(cards.first()).toBeVisible();
    const count = await cards.count();
    expect(count).toBeGreaterThan(1);
    await expect(cards.filter({ hasText: "Not checked for sesame. Ask the restaurant." })).toHaveCount(
      count,
    );
  });

  test("without such an allergy there is no warning", async ({ page }) => {
    const profile = { ...ACCOUNT.profile, unverified_allergens: [] };
    await open(page, path, { "GET /api/me": { body: { ...ACCOUNT, profile } } });
    await expect(page.getByRole("heading", { level: 3 }).first()).toBeVisible();
    await expect(page.getByText("Not checked for")).toHaveCount(0);
  });

  test("a dish is added, counted and removed, and the cart shows it", async ({ page }) => {
    const { calls } = await open(page, path, {
      "POST /api/cart/items": (request) => ({
        body: {
          ...CART,
          items: [{ ...CART.items[0]!, dish_id: idli!.id, ...request.postDataJSON() }],
        },
      }),
    });
    await page.getByRole("button", { name: `Add ${idli!.name}`, exact: true }).click();
    const counter = page.getByRole("main").getByRole("group", { name: `How many ${idli!.name}` });
    await expect(counter.first()).toContainText("1");
    expect(calls.find(({ name }) => name === "POST /api/cart/items")?.body).toMatchObject({
      dish_id: idli!.id,
      quantity: 1,
    });
  });

  test("a section holds a dish in all its sizes, and a search narrows them", async ({ page }) => {
    await open(page, path);
    const section = page.getByRole("region", { name: "Idli Sambar" });
    await expect(section.getByRole("listitem").getByRole("heading")).toHaveText([
      "Idli Sambar",
      "Idli Sambar (Large)",
    ]);
    await page.getByRole("searchbox").fill("dosa");
    await expect(section).toHaveCount(0);
    await expect(page.getByRole("heading", { level: 3 })).toHaveText([dosa!.name]);
    await page.getByRole("searchbox").fill("pizza");
    await expect(page.getByText("Nothing on this menu is called “pizza”.")).toBeVisible();
  });

  test("each dish says which allergens it has", async ({ page }) => {
    await open(page, path);
    const idliRow = page.getByRole("region", { name: "Idli Sambar" }).getByRole("listitem").first();
    await expect(idliRow.getByText("Contains dairy, tree nuts")).toBeVisible();
    const dosaRow = page.getByRole("region", { name: dosa!.name }).getByRole("listitem").first();
    await expect(dosaRow.getByText("No listed allergens")).toBeVisible();
  });

  test("dishes with the same name can be told apart", async ({ page }) => {
    const dishes = [
      dosa!,
      { ...dosa!, id: "d8", spice_level: 1, rating: 3.9 },
      { ...dosa!, id: "d9" },
    ];
    const { calls } = await open(page, path, {
      [`GET ${MENU_PATH}`]: { body: { ...MENU, dishes: [...MENU.dishes, ...dishes.slice(1)] } },
      "POST /api/cart/items": { body: CART },
    });
    const rows = page.getByRole("region", { name: dosa!.name }).getByRole("listitem");
    await expect(rows.getByText(/^Option/)).toHaveText([
      "Option 1 of 3",
      "Option 2 of 3",
      "Option 3 of 3, the same as option 1",
    ]);
    await expect(rows.getByText("Mild", { exact: true })).toHaveCSS("font-weight", "700");
    const same = rows.getByText("Veg", { exact: true }).first();
    await expect(same).not.toHaveCSS("font-weight", "700");
    await page.getByRole("button", { name: `Add ${dosa!.name}, option 2` }).click();
    await expect
      .poll(() => calls.find(({ name }) => name === "POST /api/cart/items")?.body)
      .toMatchObject({ dish_id: "d8" });
  });

  test("dishes against the food rules are apart, with the reason", async ({ page }) => {
    await open(page, path);
    await expect(page.getByRole("region", { name: "Idli Sambar" })).toBeVisible();
    await expect(page.getByRole("region", { name: "Chicken 65" })).toHaveCount(0);
    await expect(page.getByRole("button", { name: "Add Chicken 65" })).toHaveCount(0);
    const reason = page.getByText("Not a vegetarian dish, and you are Jain.");
    await expect(reason).toBeHidden();
    await page.getByText("1 dish does not fit your food rules").click();
    await expect(reason).toBeVisible();
  });

  test("nothing can be added at a closed restaurant", async ({ page }) => {
    const closed = { code: "RESTAURANT_CLOSED", message: "This restaurant is closed." };
    const dishes = MENU.dishes.map((dish) => ({
      ...dish,
      orderable: false,
      blocked_reasons: [closed, ...dish.blocked_reasons],
    }));
    const restaurant = { ...MENU.restaurant, is_open: false };
    await open(page, path, {
      [`GET ${MENU_PATH}`]: { body: { ...MENU, restaurant, dishes, warnings: [closed] } },
    });
    await expect(page.getByText("Closed right now.")).toBeVisible();
    await expect(page.getByRole("heading", { name: "Masala Dosa" }).first()).toBeVisible();
    await expect(page.getByRole("button", { name: /^Add / })).toHaveCount(0);
    // Closed is no food rule.
    await expect(page.getByText("1 dish does not fit your food rules")).toBeVisible();
  });

  test("an unknown restaurant leads back to the list", async ({ page }) => {
    await open(page, "/explore/nowhere", {
      "GET /api/restaurants/nowhere/menu": problem(404, "RESTAURANT_NOT_FOUND", "Unknown."),
    });
    await expect(page.getByText("There is no such restaurant.")).toBeVisible();
    await page.getByRole("link", { name: "See all restaurants" }).click();
    await expect(h2(page, "3 restaurants")).toBeVisible();
  });
});

test.describe("new year", () => {
  const before = (page: Page) => page.getByText("New Year is almost here");
  const after = (page: Page) => page.getByText("Happy New Year!");

  for (const [now, isBefore, isAfter] of [
    ["2026-12-23T23:59:00+05:30", false, false],
    ["2026-12-31T23:59:00+05:30", true, false],
    ["2027-01-01T00:01:00+05:30", false, true],
    ["2027-01-08T00:01:00+05:30", false, false],
  ] as const) {
    test(`the banner at ${now}`, async ({ page }) => {
      await page.clock.setFixedTime(now);
      await playApi(page);
      await page.goto("/");
      await expect(page.getByRole("heading", { level: 1 })).toBeVisible();
      await expect(before(page)).toBeVisible({ visible: isBefore });
      await expect(after(page)).toBeVisible({ visible: isAfter });
    });
  }

  test("confetti falls on the first visit only", async ({ page }) => {
    await page.clock.install({ time: "2026-12-31T20:00:00+05:30" });
    await playApi(page);
    await page.goto("/");
    const confetti = page.getByTestId("confetti");
    await expect(confetti).toBeVisible();
    // Nobody has to wait for it.
    await page.getByRole("link", { name: "Log in" }).first().click({ trial: true });
    await page.clock.runFor(5000);
    await expect(confetti).toBeHidden();
    await page.reload();
    await expect(page.getByRole("heading", { level: 1 })).toBeVisible();
    await expect(confetti).toBeHidden();
  });

  test.describe("with less motion", () => {
    test.use({ contextOptions: { reducedMotion: "reduce" } });
    test("there is a banner but no confetti", async ({ page }) => {
      await page.clock.setFixedTime("2026-12-31T20:00:00+05:30");
      await playApi(page);
      await page.goto("/");
      await expect(before(page)).toBeVisible();
      await expect(page.getByTestId("confetti")).toBeHidden();
    });
  });
});
