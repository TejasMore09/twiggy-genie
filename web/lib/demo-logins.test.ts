import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";

import { DEMO_LOGINS, DEMO_PASSWORD } from "./demo-logins.ts";

const read = (path: string) => readFileSync(new URL(path, import.meta.url), "utf8");

test("the page shows the same demo accounts as the README", () => {
  const readme = read("../../README.md");
  assert.ok(readme.includes(`The password of all three is \`${DEMO_PASSWORD}\``));
  const rows = [...readme.matchAll(/^\| `(\S+@twiggy\.example)` \| ([^|]+) \| ([^|]+) \|/gm)];
  assert.deepEqual(
    rows.map(([, email, eats, city]) => ({ email, eats, city })),
    DEMO_LOGINS,
  );
});

test("the API creates these accounts with this password", () => {
  const api = read("../../backend/app/services/demo_logins.py");
  const domain = read("../../backend/app/services/demo.py").match(/^DEMO_DOMAIN = "(.+)"/m)![1]!;
  assert.ok(api.includes(`DEMO_PASSWORD = "${DEMO_PASSWORD}"`));
  const names = [...api.matchAll(/^ {4}"(\w+)": ProfileInput\(/gm)].map(([, name]) => name);
  assert.deepEqual(
    names.map((name) => `${name}${domain}`),
    DEMO_LOGINS.map(({ email }) => email),
  );
});
