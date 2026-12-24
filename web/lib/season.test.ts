import assert from "node:assert/strict";
import { test } from "node:test";

import { firstPaintScript } from "./first-paint.ts";

/** Runs the script as the browser does, at this time and on this page. */
function firstPaint(now: string, path = "/", saved: Record<string, string> = {}) {
  const root = { dataset: {} as Record<string, string> };
  const storage = {
    getItem: (key: string) => saved[key] ?? null,
    setItem: (key: string, value: string) => (saved[key] = value),
  };
  const clock = { now: () => Date.parse(now) };
  new Function("document", "localStorage", "location", "Date", firstPaintScript)(
    { documentElement: root },
    storage,
    { pathname: path },
    clock,
  );
  return root.dataset;
}

test("the theme begins, changes and ends at midnight in India", () => {
  for (const [now, season] of [
    ["2026-12-23T23:59:59+05:30", undefined],
    ["2026-12-24T00:00:00+05:30", "before"],
    ["2026-12-31T23:59:59+05:30", "before"],
    ["2027-01-01T00:00:00+05:30", "after"],
    ["2027-01-07T23:59:59+05:30", "after"],
    ["2027-01-08T00:00:00+05:30", undefined],
    ["2027-12-31T12:00:00+05:30", undefined],
  ] as const) {
    assert.equal(firstPaint(now).season, season, now);
  }
});

test("confetti falls once, and only on the first page", () => {
  const saved = {};
  const now = "2026-12-31T20:00+05:30";
  assert.equal("confetti" in firstPaint(now, "/orders", saved), false);
  assert.equal("confetti" in firstPaint(now, "/", saved), true);
  assert.equal("confetti" in firstPaint(now, "/", saved), false);
  assert.equal("confetti" in firstPaint("2027-01-08T12:00+05:30"), false);
});

test("the theme does not disturb what the script did before", () => {
  const saved = { "twiggy-theme": "dark", "twiggy-returning": "1" };
  assert.deepEqual(firstPaint("2027-02-01T12:00+05:30", "/", saved), {
    theme: "dark",
    returning: "",
  });
});
