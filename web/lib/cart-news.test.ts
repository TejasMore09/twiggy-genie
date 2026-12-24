import assert from "node:assert/strict";
import { test } from "node:test";

import type { Cart } from "./api.ts";
import { cartNews } from "./cart-news.ts";

const cart = (total: number, items: Record<string, number>) =>
  ({
    total,
    discount: 0,
    items: Object.entries(items).map(([name, quantity]) => ({ dish_id: name, name, quantity })),
  }) as Cart;

const EMPTY = cart(0, {});
const DOSA = cart(1200, { Dosa: 1 });

test("the note says what changed", () => {
  for (const [before, after, text] of [
    [EMPTY, DOSA, "Added 1 x Dosa. Total ₹1,200"],
    [EMPTY, cart(30, { Dosa: 1, Vada: 2, Idli: 1 }), "Added 1 x Dosa and 2 more. Total ₹30"],
    [DOSA, cart(20, { Dosa: 2 }), "Now 2 x Dosa. Total ₹20"],
    [cart(20, { Dosa: 3 }), cart(20, { Dosa: 1 }), "Now 1 x Dosa. Total ₹20"],
    [DOSA, cart(20, { Vada: 1 }), "Vada instead of Dosa. Total ₹20"],
    [cart(30, { Dosa: 1, Vada: 1 }), DOSA, "Removed Vada. Total ₹1,200"],
    // The same dishes in another order, or at a new price, are not a change by anybody.
    [cart(30, { Dosa: 1, Vada: 1 }), cart(40, { Vada: 1, Dosa: 1 }), null],
    // After an order the bar goes away.
    [DOSA, EMPTY, null],
    [EMPTY, EMPTY, null],
  ] as const) {
    assert.equal(cartNews(before, after), text);
  }
});

test("the note says what an offer changed", () => {
  const cheaper = { ...DOSA, discount: 75, total: 1125 };
  assert.equal(cartNews(DOSA, cheaper), "You save ₹75. Total ₹1,125");
  assert.equal(cartNews(cheaper, DOSA), "Total ₹1,200");
  // A new dish is the news, also when it brings the discount.
  const more = { ...cart(1300, { Dosa: 1, Vada: 1 }), discount: 75 };
  assert.equal(cartNews(DOSA, more), "Added 1 x Vada. Total ₹1,300");
});
