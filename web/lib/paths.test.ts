import assert from "node:assert/strict";
import { test } from "node:test";

import { safeNext, withNext } from "./paths.ts";

test("goes back to the page that asked for login", () => {
  for (const path of ["/", "/account", "/explore?cuisine=Chinese&sort=eta", "/join/abc#menu"]) {
    const search = withNext("/login", path).replace("/login", "");
    assert.equal(safeNext(search), path);
  }
});

test("never leaves this site", () => {
  const evil = [
    "https://evil.example",
    "//evil.example",
    "/\\evil.example",
    "/\t/evil.example",
    "\\\\evil.example",
    "javascript:alert(1)",
    "evil.example",
    "//",
    "",
  ];
  for (const next of evil) {
    assert.equal(safeNext(`?${new URLSearchParams({ next })}`), "/", JSON.stringify(next));
  }
  assert.equal(safeNext(""), "/");
});
