import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";

const css = readFileSync(new URL("../app/globals.css", import.meta.url), "utf8");
const colours = new Map(
  [...css.matchAll(/--([\w-]+): light-dark\((#\w{6}), (#\w{6})\)/g)].map(
    ([, name, light, dark]) => [name, { light: light!, dark: dark! }],
  ),
);

/** The formula of WCAG 2: https://www.w3.org/TR/WCAG22/#dfn-relative-luminance */
function luminance(hex: string): number {
  const [r, g, b] = [1, 3, 5].map((start) => {
    const value = parseInt(hex.slice(start, start + 2), 16) / 255;
    return value <= 0.04045 ? value / 12.92 : ((value + 0.055) / 1.055) ** 2.4;
  });
  return 0.2126 * r! + 0.7152 * g! + 0.0722 * b!;
}

function contrast(a: string, b: string): number {
  const [dark, light] = [luminance(a), luminance(b)].sort((x, y) => x - y);
  return (light! + 0.05) / (dark! + 0.05);
}

const SURFACES = ["background", "card", "muted"];
const PAIRS: [string, string, number][] = [
  ...["foreground", "muted-foreground", "primary"].flatMap((text) =>
    SURFACES.map((surface): [string, string, number] => [text, surface, 4.5]),
  ),
  ["primary-foreground", "primary", 4.5],
  ["foreground", "warning-soft", 4.5],
  ["warning", "warning-soft", 4.5],
  ["warning", "background", 3],
  // The filled button on the amber card.
  ["primary", "warning-soft", 3],
  ...["input", "veg", "nonveg"].flatMap((mark) =>
    SURFACES.map((surface): [string, string, number] => [mark, surface, 3]),
  ),
];

for (const [front, back, least] of PAIRS) {
  for (const mode of ["light", "dark"] as const) {
    test(`${front} on ${back}, ${mode}`, () => {
      const ratio = contrast(colours.get(front)![mode], colours.get(back)![mode]);
      assert.ok(ratio >= least, `${ratio.toFixed(2)} is below ${least}`);
    });
  }
}
