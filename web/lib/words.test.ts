import assert from "node:assert/strict";
import { test } from "node:test";

import { containsText, uncheckedText } from "./words.ts";

test("a card says which allergens a dish has", () => {
  assert.equal(containsText(["dairy", "tree_nut"]), "Contains dairy, tree nuts");
  assert.equal(containsText([]), "No listed allergens");
  // Chats from before 27 December do not know, and must not say that there are none.
  assert.equal(containsText(undefined), null);
  assert.equal(containsText(null), null);
  assert.equal(containsText(["sulphite"]), "Contains sulphite");
});

test("an allergy that no menu tracks is named on every card", () => {
  assert.equal(uncheckedText([]), null);
  assert.equal(uncheckedText(["sesame"]), "Not checked for sesame. Ask the restaurant.");
  assert.equal(
    uncheckedText(["celery", "sesame", "E621"]),
    "Not checked for celery, sesame and E621. Ask the restaurant.",
  );
});
