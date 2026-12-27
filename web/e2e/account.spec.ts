/** The account page, and connecting an assistant. */
import { expect, test, type Page } from "@playwright/test";

import type { Address } from "../lib/api.ts";
import {
  ACCESS_KEY,
  ACCOUNT,
  HOUSE,
  OFFICE,
  playApi,
  problem,
  returning,
  sessionEndsAt,
  SIGNED_OUT,
} from "./api.ts";

const button = (page: Page, name: string) => page.getByRole("button", { name, exact: true });

async function open(page: Page, api: Parameters<typeof playApi>[1] = {}, path = "/account") {
  await returning(page);
  const played = await playApi(page, { "GET /api/me": { body: ACCOUNT }, ...api });
  await page.goto(path);
  await expect(page.locator("h1")).toBeVisible();
  return played;
}

const details = (page: Page) => page.getByRole("region", { name: "Your details" });
const addresses = (page: Page) => page.getByRole("region", { name: "Addresses" });
const entry = (page: Page, name: string) =>
  addresses(page).getByRole("listitem").filter({ has: page.getByRole("heading", { name }) });

test("a demo account shows no button that the server would refuse", async ({ page }) => {
  await open(page, {
    "GET /api/me": { body: { ...ACCOUNT, is_demo: true } },
    "GET /api/addresses": { body: [HOUSE, OFFICE] },
  });
  await expect(details(page)).toContainText("This is a shared demo account");
  await expect(entry(page, "Office")).toBeVisible();
  await expect(page.getByRole("button", { name: /edit|delete|add an address|deliver here/i })).toHaveCount(0);
  await expect(page.getByRole("heading", { name: "Delete account" })).toHaveCount(0);
  await expect(button(page, "Sign out")).toBeVisible();
});

test("change the details", async ({ page }) => {
  const { calls, handlers } = await open(page, {
    "PUT /api/profile": () => {
      const profile = { ...ACCOUNT.profile, display_name: "Asha R", payment_preference: "upi_demo" };
      handlers["GET /api/me"] = { body: { ...ACCOUNT, profile } };
      return { body: profile };
    },
  });
  await expect(details(page).getByText("+91 98765 43210 (not verified)")).toBeVisible();
  await button(page, "Edit your details").click();

  // Everything is filled in, so saving without a change keeps it all.
  await expect(page.getByRole("radio", { name: "Jain" })).toBeChecked();
  await expect(page.getByRole("checkbox", { name: "Peanut" })).toBeChecked();
  await expect(page.getByRole("checkbox", { name: "Dairy" })).not.toBeChecked();
  await expect(page.getByLabel("Other allergies")).toHaveValue("sesame");
  await expect(page.getByLabel("Budget per order")).toHaveValue("1500");
  await expect(page.getByLabel("Email")).not.toBeEditable();

  await page.getByLabel("Name", { exact: true }).fill("Asha R");
  await page.getByRole("radio", { name: "UPI" }).check();
  await button(page, "Save").click();
  await expect(details(page).getByRole("status")).toHaveText("Saved.");
  await expect(details(page)).toBeFocused();
  await expect(details(page).getByText("Asha R")).toBeVisible();
  await expect(details(page).getByText("UPI (demo, nothing is charged)")).toBeVisible();

  const sent = calls.findIndex(({ name }) => name === "PUT /api/profile");
  expect(calls[sent]!.body).toEqual({
    display_name: "Asha R",
    phone: "+91 98765 43210",
    diet: "jain",
    allergens: ["peanut", "tree_nut", "sesame"],
    budget: 1500,
    payment_preference: "upi_demo",
  });
  // Dishes in the cart may not fit any more.
  expect(calls.slice(sent).map(({ name }) => name)).toContain("GET /api/cart");
});

test("a wrong phone number gets the focus, and nothing is sent", async ({ page }) => {
  const { calls } = await open(page);
  await button(page, "Edit your details").click();
  await page.getByLabel("Phone").fill("12345");
  await button(page, "Save").click();
  await expect(page.getByLabel("Phone")).toBeFocused();
  await expect(page.getByText("Enter an Indian mobile number with 10 digits.")).toBeVisible();
  expect(calls.filter(({ name }) => name.startsWith("PUT"))).toEqual([]);
  await button(page, "Back").click();
  await expect(details(page).getByText("+91 98765 43210")).toBeVisible();
});

test("deliver to another address", async ({ page }) => {
  const { calls } = await open(page, {
    "POST /api/addresses/a2/use": { body: { ...OFFICE, is_default: true } },
  });
  await expect(entry(page, "Home").getByText("Food goes here")).toBeVisible();
  // The one in use cannot be deleted.
  await expect(button(page, "Delete Home")).toBeHidden();
  await button(page, "Deliver here: Office").click();
  await expect(addresses(page).getByRole("status")).toHaveText("Food now goes to Office.");
  await expect(entry(page, "Office").getByText("Food goes here")).toBeVisible();
  await expect(entry(page, "Home").getByText("Food goes here")).toBeHidden();
  const names = calls.map(({ name }) => name);
  const after = names.slice(names.indexOf("POST /api/addresses/a2/use"));
  expect(after).toContain("GET /api/me");
  expect(after).toContain("GET /api/cart");
});

test("add an address and change it", async ({ page }) => {
  const added: Address = { ...OFFICE, id: "a3", label: "Parents" };
  const { calls } = await open(page, {
    "POST /api/addresses": { status: 201, body: added },
    "PUT /api/addresses/a3": { body: { ...added, address_line: "7 New Road" } },
  });
  await button(page, "Add an address").click();
  await button(page, "Save address").click();
  await expect(page.getByLabel("Name of this address")).toBeFocused();
  await expect(page.getByText("Choose your city.")).toBeVisible();
  await page.getByLabel("Name of this address").fill("Parents");
  await page.getByLabel("City").selectOption("Pune");
  await page.getByLabel("Area").selectOption("Viman Nagar");
  await page.getByLabel("Address", { exact: true }).fill("4th floor, Phoenix Road");
  await button(page, "Save address").click();
  await expect(addresses(page).getByRole("status")).toContainText("Food still goes where");
  await expect(entry(page, "Parents")).toBeVisible();

  await button(page, "Edit Parents").click();
  await expect(page.getByLabel("City")).toHaveValue("Pune");
  await expect(page.getByLabel("Area")).toHaveValue("Viman Nagar");
  await page.getByLabel("Address", { exact: true }).fill("7 New Road");
  await button(page, "Save address").click();
  await expect(entry(page, "Parents").getByText("7 New Road, Viman Nagar, Pune")).toBeVisible();
  expect(calls.find(({ name }) => name === "PUT /api/addresses/a3")!.body).toEqual({
    label: "Parents",
    city: "Pune",
    locality: "Viman Nagar",
    address_line: "7 New Road",
  });
});

test("deleting an address asks first", async ({ page }) => {
  const { calls } = await open(page, { "DELETE /api/addresses/a2": { status: 204 } });
  await button(page, "Delete Office").click();
  await expect(page.getByRole("group", { name: "Delete Office?" })).toBeFocused();
  await button(page, "Keep it").click();
  await expect(button(page, "Delete Office")).toBeFocused();
  expect(calls.filter(({ name }) => name.startsWith("DELETE"))).toEqual([]);
  await button(page, "Delete Office").click();
  await button(page, "Yes, delete it").click();
  await expect(addresses(page).getByRole("status")).toHaveText("Office is deleted.");
  await expect(entry(page, "Office")).toBeHidden();
  await expect(entry(page, "Home")).toBeVisible();
});

test("the server's reason is shown when an address is refused", async ({ page }) => {
  await open(page, {
    "GET /api/addresses": { body: [HOUSE] },
    "POST /api/addresses": problem(
      422, "INVALID_ARGUMENT", "You already have 10 addresses.", "Delete one first.",
    ),
  });
  await button(page, "Add an address").click();
  await page.getByLabel("Name of this address").fill("One more");
  await page.getByLabel("City").selectOption("Pune");
  await page.getByLabel("Address", { exact: true }).fill("1 Road");
  await button(page, "Save address").click();
  await expect(page.getByText("You already have 10 addresses. Delete one first.")).toBeVisible();
  // What was typed is still there.
  await expect(page.getByLabel("Name of this address")).toHaveValue("One more");
});

test("deleting the account needs the right password", async ({ page }) => {
  const { calls, handlers } = await open(page, {
    "POST /api/account/delete": problem(
      403, "WRONG_PASSWORD", "This password is not right.", "Nothing was deleted.",
    ),
  });
  await button(page, "Delete my account").click();
  await expect(page.getByLabel("Your password")).toBeFocused();
  await button(page, "Delete everything").click();
  await expect(page.getByText("Enter your password.")).toBeVisible();
  expect(calls.filter(({ name }) => name === "POST /api/account/delete")).toEqual([]);

  await page.getByLabel("Your password").fill("wrong");
  await button(page, "Delete everything").click();
  await expect(page.getByText("This password is not right. Nothing was deleted.")).toBeVisible();
  await expect(page).toHaveURL("/account");

  // Only what this browser remembers counts, because the server takes long to answer.
  handlers["POST /api/account/delete"] = () => {
    handlers["GET /api/me"] = { ...SIGNED_OUT, delay: 60_000 };
    return { status: 204 };
  };
  await page.evaluate(() => localStorage.setItem("twiggy-chat", "an earlier chat"));
  await page.getByLabel("Your password").fill("right horse");
  await button(page, "Delete everything").click();
  await expect(page).toHaveURL("/");
  await expect(page.getByText("Tell Genie what you feel like eating")).toBeVisible();
  expect(await page.evaluate(() => localStorage.getItem("twiggy-chat"))).toBeNull();
  // Nothing says that the session has ended, because the user ended it.
  handlers["GET /api/me"] = SIGNED_OUT;
  await page.goto("/login");
  await expect(button(page, "Log in")).toBeVisible();
  await expect(page.getByText("Your session has ended.")).toBeHidden();
});

test("a session that ended leads to the login page and back", async ({ page }) => {
  await returning(page);
  await playApi(page, sessionEndsAt("POST /api/addresses/a2/use"));
  await page.goto("/account");
  await button(page, "Deliver here: Office").click();
  await expect(page).toHaveURL("/login?next=%2Faccount");
});

test("create a key, copy it, and remove it", async ({ page, context }) => {
  await context.grantPermissions(["clipboard-read", "clipboard-write"]);
  const { calls } = await open(
    page,
    {
      "POST /api/tokens": { status: 201, body: ACCESS_KEY },
      "DELETE /api/tokens/k1": { status: 204 },
    },
    "/account/connect",
  );
  // Only Claude has been tried, and Windows users need the whole path.
  const cursor = page.getByRole("region", { name: "Cursor" });
  await expect(cursor.getByRole("heading")).toHaveText("Or add it to Cursor (untested)");
  await expect(cursor).toContainText(String.raw`C:\Users\<you>\.cursor\mcp.json`);
  await expect(cursor).toContainText("Save as type to All files");
  const settings = page.getByLabel("Settings for Cursor");
  await expect(settings).toContainText("YOUR_ACCESS_KEY");
  await button(page, "Create a key").click();
  await expect(page.getByText("Give it a name, such as Claude.")).toBeVisible();
  await page.getByLabel("Which assistant is it for?").fill("Claude");
  await button(page, "Create a key").click();
  await expect(page.getByRole("group", { name: "Your new key" })).toBeFocused();
  expect(calls.find(({ name }) => name === "POST /api/tokens")!.body).toEqual({ name: "Claude" });

  const copied = () => page.evaluate(() => navigator.clipboard.readText());
  await button(page, "Copy the key").click();
  await expect(page.getByText("Copied.")).toBeVisible();
  expect(await copied()).toBe(ACCESS_KEY.token);
  await button(page, "Copy the settings").click();
  await expect(page.getByText("Copied.")).toHaveCount(2);
  const { twiggy } = JSON.parse(await copied()).mcpServers;
  expect(twiggy.headers).toEqual({ Authorization: `Bearer ${ACCESS_KEY.token}` });
  // The API itself, because assistants cannot connect through this site.
  expect(twiggy.url).toMatch(/^http.+[^/]\/mcp$/);
  expect(new URL(twiggy.url).origin).not.toBe(new URL(page.url()).origin);

  await button(page, "Remove Claude").click();
  await button(page, "Yes, remove it").click();
  await expect(page.getByText("Claude can no longer use your account.")).toBeVisible();
  await expect(page.getByText(ACCESS_KEY.token)).toHaveCount(0);
  await expect(settings).toContainText("YOUR_ACCESS_KEY");
});

test("what is typed while the page loads is not lost", async ({ page }) => {
  const answered = page.waitForResponse("**/api/me");
  const { calls } = await open(
    page,
    { "GET /api/me": { body: ACCOUNT, delay: 1000 } },
    "/account/connect",
  );
  await page.getByLabel("Which assistant is it for?").fill("Claude");
  await answered;
  // The cart is only asked for once the account is known.
  await expect.poll(() => calls.map(({ name }) => name)).toContain("GET /api/cart");
  await expect(page.getByLabel("Which assistant is it for?")).toHaveValue("Claude");
});

test("the guide is open to someone whose session has ended", async ({ page }) => {
  await returning(page);
  const { calls } = await playApi(page);
  await page.goto("/account/connect");
  await expect(page.getByRole("main").getByRole("link", { name: "Log in" })).toBeVisible();
  await expect(page).toHaveURL("/account/connect");
  expect(calls.map(({ name }) => name)).not.toContain("GET /api/tokens");
});

test("a key is never shown again", async ({ page }) => {
  await open(page, { "GET /api/tokens": { body: [ACCESS_KEY] } }, "/account/connect");
  await expect(page.getByText(`${ACCESS_KEY.prefix}… · not used yet`)).toBeVisible();
  await expect(page.getByText(ACCESS_KEY.token)).toHaveCount(0);
});

test("a browser that does not allow copying says so", async ({ page }) => {
  await page.addInitScript(() => {
    navigator.clipboard.writeText = () => Promise.reject(new DOMException("no", "NotAllowedError"));
  });
  await open(page, {}, "/account/connect");
  await button(page, "Copy the address").click();
  await expect(page.getByText("Select the text and copy it.")).toBeVisible();
});

test("a visitor finds the guide on the welcome page, and logs in for a key", async ({ page }) => {
  await playApi(page);
  await page.goto("/");
  await page.getByRole("link", { name: "Use it from Claude" }).click();
  await expect(page).toHaveURL("/account/connect");
  await expect(page.getByRole("heading", { name: "2. Add it to Claude" })).toBeVisible();
  await expect(page.getByRole("heading", { name: "ChatGPT: not yet" })).toBeVisible();
  await page.getByRole("main").getByRole("link", { name: "Log in" }).click();
  await expect(page).toHaveURL("/login?next=%2Faccount%2Fconnect");
});
