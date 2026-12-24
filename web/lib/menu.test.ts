import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";

import type { Dish } from "./api.ts";
import { foodReasons, searchMenu, sectionsOf } from "./menu.ts";

const dish = (name: string, blocked_reasons: Dish["blocked_reasons"] = []) =>
  ({ id: name, name, blocked_reasons }) as Dish;

test("a dish in all its sizes is one section", () => {
  const names = ["Idli (Large)", "Veg Thali (Coastal)", "Idli", "Idli (Combo)", "Veg Thali"];
  assert.deepEqual(
    sectionsOf(names.map((name) => dish(name))).map(({ name, dishes }) => [name, dishes.length]),
    [
      ["Idli", 3],
      ["Veg Thali (Coastal)", 1],
      ["Veg Thali", 1],
    ],
  );
});

test("no size in the provided files is missed", () => {
  const file = new URL("../../data/dishes.json", import.meta.url);
  const dishes = JSON.parse(readFileSync(file, "utf8")) as Dish[];
  const brackets = new Set(
    sectionsOf(dishes).flatMap(({ name }) => name.match(/\(.*\)/)?.[0] ?? []),
  );
  assert.deepEqual([...brackets], ["(Coastal)"]);
});

test("a closed restaurant is no reason of the food rules", () => {
  const closed = { code: "RESTAURANT_CLOSED", message: "It is closed." };
  const away = { code: "OUT_OF_DELIVERY_AREA", message: "It is far away." };
  const dairy = { code: "ALLERGEN_CONFLICT", message: "Contains dairy." };
  assert.deepEqual(foodReasons(dish("Idli", [closed, away])), []);
  assert.deepEqual(foodReasons(dish("Kheer", [closed, dairy])), ["Contains dairy."]);
});

test("a search in the menu needs every word, in any order", () => {
  const dishes = ["Masala Dosa", "Plain Dosa", "Masala Chai"].map((name) => dish(name));
  const find = (text: string) => searchMenu(dishes, text).map(({ name }) => name);
  assert.deepEqual(find("dosa  MAS"), ["Masala Dosa"]);
  assert.deepEqual(find(" "), ["Masala Dosa", "Plain Dosa", "Masala Chai"]);
  assert.deepEqual(find("pizza"), []);
});
