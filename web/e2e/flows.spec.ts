/** What happens when somebody uses the pages, and when things go wrong. */
import { expect, test, type Page } from "@playwright/test";

import { ACCOUNT, playApi, problem, returning, SIGNED_OUT } from "./api.ts";

/** The page asks again for more than a minute before it gives up. */
async function afterMinutes(page: Page, text: string) {
  await expect(async () => {
    await page.clock.fastForward(10_000);
    await expect(page.getByText(text)).toBeVisible({ timeout: 200 });
  }).toPass();
}

const HELLO = { name: "Hello, Asha" };

async function fillSignUp(page: Page) {
  await page.getByLabel("Name").fill("Asha");
  await page.getByLabel("Email").fill("asha@example.com");
  await page.getByLabel("Password", { exact: true }).fill("a long password");
  await page.getByRole("radio", { name: "Jain" }).check();
  await page.getByRole("checkbox", { name: "Tree nuts" }).check();
  await page.getByLabel(/Other allergies/).fill("sesame");
  await page.getByLabel(/Budget/).fill("1500");
  await page.getByLabel("City").selectOption("Pune");
  await page.getByLabel("Area").selectOption("Kothrud");
  await page.getByLabel(/Address/).fill("12 Lane 4");
}

async function fillLogin(page: Page) {
  await page.getByLabel("Email").fill("asha@example.com");
  await page.getByLabel("Password", { exact: true }).fill("a long password");
}

test("sign up from the welcome page", async ({ page }) => {
  const { calls, handlers } = await playApi(page, {
    "POST /api/auth/signup": () => {
      handlers["GET /api/me"] = { body: ACCOUNT };
      return { status: 201, body: ACCOUNT };
    },
  });
  await page.goto("/");
  await page.getByRole("link", { name: "Create an account" }).click();
  await fillSignUp(page);
  await page.getByRole("button", { name: "Create account" }).click();
  await expect(page.getByRole("heading", HELLO)).toBeVisible();
  await expect(page).toHaveURL("/");
  expect(calls.find(({ name }) => name === "POST /api/auth/signup")?.body).toEqual({
    email: "asha@example.com",
    password: "a long password",
    profile: {
      display_name: "Asha",
      diet: "jain",
      allergens: ["tree_nut", "sesame"],
      budget: 1500,
      city: "Pune",
      locality: "Kothrud",
      address_line: "12 Lane 4",
    },
  });
});

test("nothing about food is chosen in advance", async ({ page }) => {
  await playApi(page);
  await page.goto("/signup");
  await expect(page.getByRole("radio")).toHaveCount(4);
  expect(await page.locator("input:checked").count()).toBe(0);
});

test("wrong fields are explained, and the first one gets the focus", async ({ page }) => {
  const { calls } = await playApi(page);
  await page.goto("/signup");
  await fillSignUp(page);
  await page.getByLabel("Password", { exact: true }).fill("short");
  await page.getByLabel(/Address/).fill("");
  await page.getByRole("button", { name: "Create account" }).click();
  const password = page.getByLabel("Password", { exact: true });
  await expect(password).toBeFocused();
  await expect(password).toHaveAccessibleDescription(/Use at least 8 characters\./);
  await expect(page.getByLabel(/Address/)).toHaveAccessibleDescription(/Enter your address\./);
  // What was right is still there.
  await expect(page.getByLabel("Email")).toHaveValue("asha@example.com");
  expect(calls.map(({ name }) => name)).not.toContain("POST /api/auth/signup");
});

test("a missing diet gets the focus", async ({ page }) => {
  await playApi(page);
  await page.goto("/signup");
  await page.getByLabel("Name").fill("Asha");
  await page.getByLabel("Email").fill("asha@example.com");
  await page.getByLabel("Password", { exact: true }).fill("a long password");
  await page.getByRole("button", { name: "Create account" }).click();
  await expect(page.getByRole("radio", { name: "Vegetarian No meat" })).toBeFocused();
  await expect(page.getByRole("group", { name: "Diet" })).toHaveAccessibleDescription(
    "Choose what you eat.",
  );
});

test("the areas belong to the city", async ({ page }) => {
  await playApi(page);
  await page.goto("/signup");
  await expect(page.getByLabel("Area")).toBeDisabled();
  await page.getByLabel("City").selectOption("Pune");
  await page.getByLabel("Area").selectOption("Viman Nagar");
  await page.getByLabel("City").selectOption("Bengaluru");
  await expect(page.getByLabel("Area").locator("option")).toHaveText([
    "City centre",
    "Indiranagar",
  ]);
  await expect(page.getByLabel("Area")).toHaveValue("City centre");
});

test("an email that already has an account", async ({ page }) => {
  await playApi(page, {
    "POST /api/auth/signup": problem(
      409,
      "EMAIL_TAKEN",
      "An account with this email already exists.",
      "Log in instead.",
    ),
  });
  await page.goto("/signup");
  await fillSignUp(page);
  await page.getByRole("button", { name: "Create account" }).click();
  await expect(page.getByLabel("Email")).toBeFocused();
  await expect(page.getByLabel("Email")).toHaveAccessibleDescription(/already exists.*Log in/);
});

test("the choices could not be loaded", async ({ page }) => {
  const { handlers } = await playApi(page, {
    "GET /api/profile/options": { status: 502, body: "<h1>Bad gateway</h1>" },
  });
  await page.clock.install();
  await page.goto("/signup");
  await page.getByLabel("Name").fill("Asha");
  await afterMinutes(page, "Twiggy is not answering right now.");
  handlers["GET /api/profile/options"] = {
    body: { diets: ["veg"], allergens: ["soy"], localities: { Pune: ["City centre"] } },
  };
  await page.getByRole("button", { name: "Try again" }).click();
  await expect(page.getByRole("radio")).toHaveCount(1);
  await expect(page.getByLabel("Name")).toHaveValue("Asha");
});

test("a page that needs an account asks for login and comes back", async ({ page }) => {
  const { calls, handlers } = await playApi(page, {
    "POST /api/auth/login": () => {
      handlers["GET /api/me"] = { body: ACCOUNT };
      return { status: 204 };
    },
  });
  await page.goto("/account");
  await expect(page).toHaveURL("/login?next=%2Faccount");
  await expect(page.getByRole("link", { name: "Create an account" })).toHaveAttribute(
    "href",
    "/signup?next=%2Faccount",
  );
  await fillLogin(page);
  // Enter sends the form too.
  await page.keyboard.press("Enter");
  await expect(page).toHaveURL("/account");
  await expect(page.getByText("12 Lane 4, Kothrud, Pune")).toBeVisible();
  expect(calls.find(({ name }) => name === "POST /api/auth/login")?.body).toEqual({
    email: "asha@example.com",
    password: "a long password",
  });
});

test("a link cannot send a user to another site after login", async ({ page, baseURL }) => {
  await playApi(page, { "GET /api/me": { body: ACCOUNT } });
  await page.goto("/login?next=//evil.example/account");
  await expect(page.getByRole("heading", HELLO)).toBeVisible();
  expect(page.url()).toBe(`${baseURL}/`);
});

test("a wrong password", async ({ page }) => {
  await playApi(page, {
    "POST /api/auth/login": problem(401, "NOT_AUTHENTICATED", "Wrong email or password."),
  });
  await page.goto("/login");
  await fillLogin(page);
  await page.getByRole("button", { name: "Log in", exact: true }).click();
  await expect(page.getByRole("alert").getByText("Wrong email or password.")).toBeVisible();
  await expect(page.getByLabel("Email")).toHaveValue("asha@example.com");
});

for (const { path, from, to } of [
  { path: "/", from: "the landing page", to: "/" },
  { path: "/login?next=%2Faccount", from: "the login page", to: "/account" },
]) {
  test(`one tap logs in to the demo account, from ${from}`, async ({ page }) => {
    let isSignedIn = false;
    const { calls } = await playApi(page, {
      "GET /api/me": () => (isSignedIn ? { body: ACCOUNT } : SIGNED_OUT),
      "POST /api/auth/login": () => {
        isSignedIn = true;
        return { body: ACCOUNT, delay: 200 };
      },
    });
    await page.goto(path);
    const box = page.getByRole("region", { name: "Try a demo account" });
    for (const name of ["veg", "jain", "nonveg"]) {
      await expect(box.getByText(`${name}@twiggy.example`, { exact: true })).toBeVisible();
    }
    await expect(box.getByText("order-with-genie")).toBeVisible();
    await box.getByRole("button", { name: "Log in as veg demo" }).dblclick();
    await expect(page.getByRole("navigation", { name: "Main" })).toBeVisible();
    await expect(page).toHaveURL(to);
    await expect(box).toHaveCount(0);
    const sent = calls.filter(({ name }) => name === "POST /api/auth/login");
    expect(sent.map(({ body }) => body)).toEqual([
      { email: "veg@twiggy.example", password: "order-with-genie" },
    ]);
  });
}

test("a demo login that fails says why, in its own box", async ({ page }) => {
  await playApi(page, {
    "GET /api/me": SIGNED_OUT,
    "POST /api/auth/login": problem(500, "INTERNAL", "Something went wrong."),
  });
  await page.goto("/");
  const box = page.getByRole("region", { name: "Try a demo account" });
  await box.getByRole("button", { name: "Log in as veg demo" }).click();
  await expect(box.getByRole("alert")).toContainText("Something went wrong.");
  await expect(box.getByRole("button", { name: "Log in as veg demo" })).toBeEnabled();
});

test("too many attempts count down, and then login works again", async ({ page }) => {
  await playApi(page, {
    "POST /api/auth/login": {
      ...problem(429, "RATE_LIMITED", "Too many requests."),
      headers: { "Retry-After": "3" },
    },
  });
  await page.goto("/login");
  await fillLogin(page);
  await page.getByRole("button", { name: "Log in", exact: true }).click();
  await expect(page.getByText("You can try again in 2 s.")).toBeVisible();
  await expect(page.getByRole("button", { name: "Log in", exact: true })).toBeDisabled();
  await expect(page.getByText("You can try again now.")).toBeVisible();
  await expect(page.getByRole("button", { name: "Log in", exact: true })).toBeEnabled();
});

test("a double tap sends one request", async ({ page }) => {
  const { calls } = await playApi(page, {
    "POST /api/auth/login": { ...problem(401, "NOT_AUTHENTICATED", "Wrong."), delay: 300 },
  });
  await page.goto("/login");
  await fillLogin(page);
  await page.locator("form").evaluate((form: HTMLFormElement) => {
    form.requestSubmit();
    form.requestSubmit();
  });
  await expect(page.getByText("Wrong.")).toBeVisible();
  expect(calls.filter(({ name }) => name === "POST /api/auth/login")).toHaveLength(1);
});

test("the password can be shown", async ({ page }) => {
  await playApi(page);
  await page.goto("/login");
  const password = page.getByLabel("Password", { exact: true });
  await expect(password).toHaveAttribute("type", "password");
  await page.getByRole("button", { name: "Show password" }).click();
  await expect(password).toHaveAttribute("type", "text");
});

test.describe("without JavaScript", () => {
  test.use({ javaScriptEnabled: false });
  test("a password never gets into the address of the page", async ({ page }) => {
    for (const path of ["/login", "/signup"]) {
      await page.goto(path);
      await expect(page.locator("form")).toHaveAttribute("method", "post");
    }
  });
});

test("a session that ended says so", async ({ page }) => {
  await returning(page);
  await playApi(page);
  await page.goto("/account");
  await expect(page.getByText("Your session has ended.")).toBeVisible();
  // It is only said once.
  await page.reload();
  await expect(page.getByRole("button", { name: "Log in", exact: true })).toBeVisible();
  await expect(page.getByText("Your session has ended.")).toBeHidden();
});

test("someone who is signed in never sees the welcome page", async ({ page }) => {
  await returning(page);
  await playApi(page, { "GET /api/me": { body: ACCOUNT, delay: 4000 } });
  await page.goto("/");
  await expect(page.getByRole("navigation", { name: "Main" })).toBeVisible();
  await expect(page.getByText("Tell Genie what you feel like eating")).toBeHidden();
  await expect(page.getByText("Waking the kitchen…")).toBeVisible();
  await expect(page.getByRole("heading", HELLO)).toBeVisible();
});

test("a new visitor sees the welcome page at once, even if the API sleeps", async ({ page }) => {
  await playApi(page, { "GET /api/me": { ...SIGNED_OUT, delay: 60_000 } });
  await page.goto("/");
  await expect(page.getByText("Tell Genie what you feel like eating")).toBeVisible();
  await expect(page.getByRole("navigation", { name: "Main" })).toBeHidden();
});

test("the server fails, and a second try works", async ({ page }) => {
  await returning(page);
  const { handlers } = await playApi(page, { "GET /api/me": { status: 502, body: "<h1>x</h1>" } });
  await page.clock.install();
  await page.goto("/account");
  await expect(page.getByText("Loading").first()).toBeAttached();
  await afterMinutes(page, "Twiggy is not answering right now.");
  handlers["GET /api/me"] = { body: ACCOUNT };
  await page.getByRole("button", { name: "Try again" }).click();
  await expect(page.getByText("12 Lane 4, Kothrud, Pune")).toBeVisible();
});

test("sign out", async ({ page }) => {
  await returning(page);
  const { handlers } = await playApi(page, {
    "GET /api/me": { body: ACCOUNT },
    "POST /api/auth/logout": () => {
      handlers["GET /api/me"] = { ...SIGNED_OUT, delay: 60_000 };
      return { status: 204 };
    },
  });
  await page.goto("/account");
  await page.getByRole("button", { name: "Sign out" }).click();
  await expect(page).toHaveURL("/");
  // At once, before the server has said who is signed in.
  await expect(page.getByText("Tell Genie what you feel like eating")).toBeVisible();
  handlers["GET /api/me"] = SIGNED_OUT;
  await page.goto("/login");
  await expect(page.getByRole("button", { name: "Log in", exact: true })).toBeVisible();
  await expect(page.getByText("Your session has ended.")).toBeHidden();
});

test("the chosen theme is there before the first paint", async ({ page }) => {
  await returning(page);
  await playApi(page, { "GET /api/me": { body: ACCOUNT } });
  await page.emulateMedia({ colorScheme: "light" });
  await page.goto("/account");
  const background = () =>
    page.evaluate(() => getComputedStyle(document.body).backgroundColor);
  expect(await background()).toBe("rgb(255, 249, 242)");
  await page.getByRole("radio", { name: "Dark" }).check();
  expect(await background()).toBe("rgb(26, 18, 22)");

  // The scripts of the site are held back, so only the small script in <head> has run.
  await page.route("**/_next/static/**/*.js", () => {});
  await page.reload({ waitUntil: "commit" });
  await expect(page.locator("h1")).toBeVisible();
  expect(await background()).toBe("rgb(26, 18, 22)");

  await page.unroute("**/_next/static/**/*.js");
  await page.reload();
  await expect(page.getByRole("radio", { name: "Dark" })).toBeChecked();
  await page.getByRole("radio", { name: "Same as my device" }).check();
  expect(await background()).toBe("rgb(255, 249, 242)");
  await page.emulateMedia({ colorScheme: "dark" });
  expect(await background()).toBe("rgb(26, 18, 22)");
});

test("offline", async ({ page, context }) => {
  await playApi(page);
  await page.goto("/login");
  await context.setOffline(true);
  await expect(page.getByText("You are offline.")).toBeVisible();
  await context.setOffline(false);
  await expect(page.getByText("You are offline.")).toBeHidden();
});

test("the keyboard can skip the navigation", async ({ page }) => {
  await returning(page);
  await playApi(page, { "GET /api/me": { body: ACCOUNT } });
  await page.goto("/account");
  await expect(page.getByRole("button", { name: "Sign out" })).toBeVisible();
  await page.keyboard.press("Tab");
  await expect(page.getByRole("link", { name: "Skip to content" })).toBeFocused();
  await page.keyboard.press("Enter");
  await page.keyboard.press("Tab");
  await expect(page.getByRole("button", { name: "Edit your details" })).toBeFocused();
});

test("email and address are plain text, also on an iPhone", async ({ page }) => {
  await returning(page);
  await playApi(page, { "GET /api/me": { body: ACCOUNT } });
  await page.goto("/account");
  await expect(page.getByText("asha@example.com")).toBeVisible();
  await expect(page.locator("main a")).toHaveText(["Connect an assistant"]);
  // Safari reads this and leaves such texts alone.
  const content = await page.locator("meta[name=format-detection]").getAttribute("content") ?? "";
  for (const kind of ["email", "address", "telephone"]) expect(content).toContain(`${kind}=no`);
});

for (const colorScheme of ["light", "dark"] as const) {
  test.describe(`choices, ${colorScheme}`, () => {
    test.use({ colorScheme });
    test("an unselected choice is empty, and a selected one is not", async ({ page }) => {
      await returning(page);
      await playApi(page, { "GET /api/me": { body: ACCOUNT } });
      await page.goto("/account");
      const style = (name: string) =>
        page.getByRole("radio", { name }).evaluate((radio) => {
          const { appearance, backgroundColor, borderTopWidth } = getComputedStyle(radio);
          return { appearance, backgroundColor, borderTopWidth };
        });
      const empty = { appearance: "none", backgroundColor: "rgba(0, 0, 0, 0)" };
      await expect(page.getByRole("radio", { name: "Same as my device" })).toBeChecked();
      expect(await style("Light")).toEqual({ ...empty, borderTopWidth: "2px" });
      expect(await style("Same as my device")).toEqual({ ...empty, borderTopWidth: "6px" });
    });
  });
}
