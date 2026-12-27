import assert from "node:assert/strict";
import { test } from "node:test";

import { containsText } from "./words.ts";

test("a card says which allergens a dish has", () => {
  assert.equal(containsText(["dairy", "tree_nut"]), "Contains dairy, tree nuts");
  assert.equal(containsText([]), "No listed allergens");
  // Chats from before 27 December do not know, and must not say that there are none.
  assert.equal(containsText(undefined), null);
  assert.equal(containsText(null), null);
  assert.equal(containsText(["sulphite"]), "Contains sulphite");
});
