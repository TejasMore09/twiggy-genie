/** The logo and the pictures for phones, bookmarks and shared links. */
import { expect, test } from "@playwright/test";

import { playApi, SIGNED_OUT } from "./api.ts";

test("every picture that a phone, a tab or a shared link asks for exists", async ({ page }) => {
  await playApi(page, { "GET /api/me": SIGNED_OUT });
  await page.goto("/login");
  const links = await page
    .locator("link[rel=icon], link[rel=apple-touch-icon], link[rel=manifest]")
    .evaluateAll((all) => all.map((link) => link.getAttribute("href")!));
  expect(links.length).toBeGreaterThanOrEqual(4);

  const shared = page.locator("meta[property='og:image']");
  // Without a full address, an app that shows a shared link finds no picture.
  await expect(shared).toHaveAttribute("content", /^https?:\/\/.+\/opengraph-image/);
  await expect(page.locator("meta[name='twitter:card']")).toHaveAttribute(
    "content",
    "summary_large_image",
  );
  links.push(new URL((await shared.getAttribute("content"))!).pathname);

  const manifest = (await (await page.request.get("/manifest.webmanifest")).json()) as {
    icons: { src: string }[];
  };
  links.push(...manifest.icons.map(({ src }) => src));
  for (const name of ["twiggy-logo", "twiggy-logo-dark", "twiggy-mark", "genie-mark"]) {
    links.push(`/brand/${name}.svg`);
  }
  for (const link of links) {
    const answer = await page.request.get(link);
    expect(answer.status(), link).toBe(200);
    expect(answer.headers()["content-type"], link).toMatch(/^image\/|manifest/);
  }
  // Only a link of a friend brings an invitation. By now it would be there.
  await expect(page.getByRole("button", { name: "Log in", exact: true })).toBeEnabled();
  await expect(page.getByText("A friend invites you")).toHaveCount(0);
});
