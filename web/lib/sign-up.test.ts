import assert from "node:assert/strict";
import { test } from "node:test";

import { readSignUp } from "./sign-up.ts";

const GOOD: [string, string][] = [
  ["name", "  Asha "],
  ["email", " asha@example.com "],
  ["password", " pass word "],
  ["diet", "jain"],
  ["allergens", "peanut"],
  ["allergens", "soy"],
  ["otherAllergens", "sesame, , mustard seeds,तिल"],
  ["budget", " 500 "],
  ["city", "Pune"],
  ["locality", "Kothrud"],
  ["address", "12 Lane 4"],
];

function read(changes: Record<string, string> = {}) {
  const form = new FormData();
  for (const [name, value] of GOOD) if (!(name in changes)) form.append(name, value);
  for (const [name, value] of Object.entries(changes)) form.append(name, value);
  return readSignUp(form);
}

test("reads the whole form", () => {
  assert.deepEqual(read(), {
    problems: {},
    input: {
      email: "asha@example.com",
      password: " pass word ",
      profile: {
        display_name: "Asha",
        diet: "jain",
        allergens: ["peanut", "soy", "sesame", "mustard seeds", "तिल"],
        budget: 500,
        city: "Pune",
        locality: "Kothrud",
        address_line: "12 Lane 4",
      },
    },
  });
});

test("optional fields can stay empty", () => {
  const { input, problems } = read({ otherAllergens: "", budget: "" });
  assert.deepEqual(problems, {});
  assert.deepEqual(input.profile.allergens, ["peanut", "soy"]);
  assert.equal(input.profile.budget, null);
});

const WRONG: [string, string, string][] = [
  ["name", "  ", "name"],
  ["email", "", "email"],
  ["email", "asha@example", "email"],
  ["email", "asha example@x.com", "email"],
  ["password", "1234567", "password"],
  // Four characters that JavaScript counts as eight.
  ["password", "🍛🍛🍛🍛", "password"],
  ["budget", "0", "budget"],
  ["budget", "-5", "budget"],
  ["budget", "99.5", "budget"],
  ["budget", "1e3", "budget"],
  ["budget", "1000001", "budget"],
  ["budget", "five", "budget"],
  ["otherAllergens", "sesame; <b>", "otherAllergens"],
  ["otherAllergens", "a".repeat(41), "otherAllergens"],
  ["otherAllergens", Array(19).fill("x").join(","), "otherAllergens"],
  ["city", "", "city"],
  ["address", " ", "address"],
  ["diet", "", "diet"],
];

for (const [field, value, problem] of WRONG) {
  test(`${field} ${JSON.stringify(value.slice(0, 20))} is a problem`, () => {
    assert.deepEqual(Object.keys(read({ [field]: value }).problems), [problem]);
  });
}
