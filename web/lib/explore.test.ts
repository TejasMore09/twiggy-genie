import assert from "node:assert/strict";
import { test } from "node:test";

import {
  activeFilters,
  explorePath,
  filtersOf,
  optionsOf,
  searchPath,
  type Filters,
} from "./explore.ts";

const read = (query: string) => filtersOf(new URLSearchParams(query));

const ALL: Filters = {
  query: "dal & rice",
  cuisine: "North Indian",
  max_price: 299,
  max_eta_minutes: 25,
  min_rating: 4.5,
  max_distance_km: 5,
  max_spice: 0,
  veg_only: true,
  jain_only: true,
  has_offer: true,
  sort: "distance",
};

test("the filters survive the way through the address", () => {
  assert.deepEqual(read(explorePath(ALL).split("?")[1]!), ALL);
  assert.equal(explorePath({}), "/explore");
});

test("an address with nonsense gives no wrong filter and no error", () => {
  for (const query of [
    "max_price=abc",
    "max_price=",
    "max_price=0",
    "max_price=-5",
    "max_price=99.5",
    "max_price=100001",
    "max_price=Infinity",
    "min_rating=5.1",
    "min_rating=-1",
    "max_distance_km=0",
    "max_spice=6",
    "veg_only=yes",
    "jain_only=false",
    "sort=toString",
    "sort=nearest",
    "query=%20%20",
    "city=Delhi",
    "limit=1000",
    "include_closed=false",
  ]) {
    assert.deepEqual(read(query), {}, query);
  }
  assert.equal(read(`query=${"a".repeat(500)}`).query?.length, 100);
  assert.equal(read("max_spice=0").max_spice, 0);
  assert.equal(read("min_rating=0").min_rating, 0);
});

test("the usual order and removed filters are not in the address", () => {
  assert.equal(explorePath({ sort: "relevance", query: undefined }), "/explore");
  assert.equal(explorePath({ max_spice: 0 }), "/explore?max_spice=0");
});

test("the search asks for closed restaurants too", () => {
  assert.equal(searchPath({}), "/api/restaurants?include_closed=true");
  assert.equal(
    searchPath({ query: "a&b" }),
    "/api/restaurants?query=a%26b&include_closed=true",
  );
});

test("each filter has a chip, but the order of the list has none", () => {
  assert.deepEqual(
    activeFilters(ALL).map(({ label }) => label),
    [
      "“dal & rice”",
      "North Indian",
      "Veg dishes",
      "Jain",
      "With an offer",
      "Up to ₹299",
      "Up to 25 min",
      "Rated 4.5 or higher",
      "Up to 5 km",
      "Not spicy",
    ],
  );
  assert.deepEqual(
    activeFilters({ max_spice: 1 }).map(({ label }) => label),
    ["Up to mild"],
  );
});

test("a value from a link can be seen in the menu", () => {
  assert.deepEqual(optionsOf("max_eta_minutes", 30), [25, 30, 35, 45]);
  assert.deepEqual(optionsOf("max_eta_minutes", 35), [25, 35, 45]);
  assert.deepEqual(optionsOf("max_eta_minutes", undefined), [25, 35, 45]);
});
