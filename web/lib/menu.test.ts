import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";

import type { Dish } from "./api.ts";
import { foodReasons, optionsOf, searchMenu, sectionsOf } from "./menu.ts";

const dish = (name: string, blocked_reasons: Dish["blocked_reasons"] = []) =>
  ({ id: name, name, blocked_reasons }) as Dish;

const file = new URL("../../data/dishes.json", import.meta.url);
const provided = JSON.parse(readFileSync(file, "utf8")) as (Dish & { restaurant_id: string })[];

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
  const brackets = new Set(
    sectionsOf(provided).flatMap(({ name }) => name.match(/\(.*\)/)?.[0] ?? []),
  );
  assert.deepEqual([...brackets], ["(Coastal)"]);
});

test("dishes with the same name are numbered, and say what differs", () => {
  const same = { name: "Egg Rice", price: 228, prep_minutes: 20, spice_level: 3, rating: 4 };
  const egg = (id: string, changes: Partial<Dish>) => ({ id, ...same, ...changes }) as Dish;
  const options = optionsOf([
    egg("a", {}),
    dish("Idli"),
    egg("b", { spice_level: 1 }),
    egg("c", { rating: 4.1 }),
    egg("d", { rating: 4.1 }),
  ]);
  const differs = ["spice_level", "rating"];
  assert.deepEqual(Object.fromEntries(options), {
    a: { number: 1, of: 4, differs },
    b: { number: 2, of: 4, differs },
    c: { number: 3, of: 4, differs },
    d: { number: 4, of: 4, differs, sameAs: 3 },
  });
});

test("dishes that differ only in something the row does not show are not called the same", () => {
  const plain = dish("Idli");
  const options = optionsOf([plain, { ...plain, id: "x", allergens: ["soy"] }]);
  assert.equal(options.get("x")!.sameAs, undefined);
});

test("in the provided files, every double name has something to tell it apart", () => {
  const menus = Map.groupBy(provided, ({ restaurant_id }) => restaurant_id);
  let same = 0;
  for (const dishes of menus.values()) {
    for (const { number, differs, sameAs } of optionsOf(dishes).values()) {
      if (sameAs) same += 1;
      // The first of two equal ones needs nothing. The second one says that it is the same.
      else assert.ok(differs.length > 0 || number === 1);
    }
  }
  assert.equal(same, 2);
});

test("dishes with the same name stand together in their section", () => {
  const names = ["Idli", "Idli (Large)", "Idli", "Idli (Large)"];
  const [section] = sectionsOf(names.map((name) => dish(name)));
  assert.deepEqual(
    section!.dishes.map(({ name }) => name),
    ["Idli", "Idli", "Idli (Large)", "Idli (Large)"],
  );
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
