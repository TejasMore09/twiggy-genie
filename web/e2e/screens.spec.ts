/** Every screen, on a phone and on a wide screen, in light and dark. */
import AxeBuilder from "@axe-core/playwright";
import { expect, test, type Page } from "@playwright/test";

import { ACCOUNT, playApi, returning } from "./api.ts";

const SIGNED_IN = { "GET /api/me": { body: ACCOUNT } };

type Screen = { name: string; path: string; signedIn?: true; open?: (page: Page) => Promise<void> };
const SCREENS: Screen[] = [
  { name: "landing", path: "/" },
  { name: "login", path: "/login" },
  {
    name: "login with errors",
    path: "/login",
    open: async (page) => {
      await page.getByRole("button", { name: "Log in" }).click();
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
    open: (page) => expect(page.getByRole("heading", { name: "Hello, Asha" })).toBeVisible(),
  },
  {
    name: "account",
    path: "/account",
    signedIn: true,
    open: (page) => expect(page.getByText("sesame")).toBeVisible(),
  },
  { name: "not found", path: "/pizza" },
];

for (const { size, viewport } of [
  { size: "phone", viewport: { width: 375, height: 812 } },
  { size: "small phone", viewport: { width: 360, height: 640 } },
  { size: "desktop", viewport: { width: 1280, height: 800 } },
]) {
  for (const colorScheme of ["light", "dark"] as const) {
    test.describe(`${size}, ${colorScheme}`, () => {
      test.use({ viewport, colorScheme });

      for (const { name, path, signedIn, open } of SCREENS) {
        test(name, async ({ page }) => {
          const errors: string[] = [];
          page.on("pageerror", (error) => errors.push(error.message));
          if (signedIn) await returning(page);
          await playApi(page, signedIn ? SIGNED_IN : {});
          await page.goto(path);
          await open?.(page);
          await expect(page.getByRole("heading", { level: 1 })).toHaveCount(1);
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
          expect(errors).toEqual([]);
        });
      }
    });
  }
}

/** Everything that can be tapped and is lower than 44 px. The tile around a radio button counts. */
async function tooSmall(page: Page): Promise<string[]> {
  return page.locator("a, button, input, select").evaluateAll((elements) =>
    elements
      .map((element) => element.closest("label") ?? element)
      .filter((element) => {
        const { width, height } = element.getBoundingClientRect();
        // The skip link has no size until it gets the focus.
        return width > 1 && height > 0 && height < 44;
      })
      .map((element) => element.outerHTML.slice(0, 120)),
  );
}
