import assert from "node:assert/strict";
import { test } from "node:test";

import { cursorConfig } from "./connect.ts";
import { readAddress, readProfile } from "./profile-form.ts";
import { phoneNumber } from "./words.ts";

function form(values: Record<string, string>): FormData {
  const form = new FormData();
  for (const [name, value] of Object.entries(values)) form.append(name, value);
  return form;
}

const PERSON = { name: " Asha ", diet: "jain", payment: "upi_demo" };

test("reads the details, and an empty phone number is none", () => {
  assert.deepEqual(readProfile(form({ ...PERSON, phone: " " })), {
    problems: {},
    input: {
      display_name: "Asha",
      diet: "jain",
      allergens: [],
      budget: null,
      phone: null,
      payment_preference: "upi_demo",
    },
  });
});

test("a phone number is sent as it was typed, and the API gives it one form", () => {
  for (const phone of ["9123456789", "+91 91234 56789", "09123456789", "(91) 9123456789"]) {
    const { input, problems } = readProfile(form({ ...PERSON, phone }));
    assert.deepEqual([input.phone, problems], [phone, {}]);
  }
  for (const phone of ["12345", "5123456789", "+1 9123456789", "abc"]) {
    assert.deepEqual(Object.keys(readProfile(form({ ...PERSON, phone })).problems), ["phone"]);
  }
  assert.equal(phoneNumber("+919123456789"), "+91 91234 56789");
});

test("reads an address, and names what is missing", () => {
  const good = { label: " Office ", city: "Pune", locality: "Kothrud", address: "4 Hill Road" };
  assert.deepEqual(readAddress(form(good)), {
    problems: {},
    input: { label: "Office", city: "Pune", locality: "Kothrud", address_line: "4 Hill Road" },
  });
  assert.deepEqual(Object.keys(readAddress(form({})).problems).sort(), ["address", "city", "label"]);
});

test("the settings for Cursor hold the address and the key", () => {
  const url = "https://api.example.com/mcp";
  assert.deepEqual(JSON.parse(cursorConfig(url, "twg_x")), {
    mcpServers: { twiggy: { url, headers: { Authorization: "Bearer twg_x" } } },
  });
  assert.match(cursorConfig(url), /YOUR_ACCESS_KEY/);
});
