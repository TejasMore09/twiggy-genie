import type { Dish } from "./api.ts";

/** The dataset writes sizes like this. "Veg Thali (Coastal)" is not a size. */
const SIZE = / \((Regular|Large|Combo|Special)\)$/;
/** Reasons that are about the restaurant. All others are about the user's food rules. */
const ABOUT_THE_PLACE = ["RESTAURANT_CLOSED", "OUT_OF_DELIVERY_AREA"];

export type Section = { name: string; dishes: Dish[] };

function byName(dishes: Dish[]): Dish[][] {
  const named = new Map<string, Dish[]>();
  for (const dish of dishes) named.set(dish.name, [...(named.get(dish.name) ?? []), dish]);
  return [...named.values()];
}

/** What a row shows about a dish, and what can tell two dishes with the same name apart. */
export type Fact = "price" | "prep_minutes" | "spice_level" | "rating";
const FACTS: Fact[] = ["price", "prep_minutes", "spice_level", "rating"];

/** One of several dishes with the same name in the same restaurant. */
export type Option = {
  number: number;
  of: number;
  /** The facts that are not the same for all of them. */
  differs: Fact[];
  /** The number of an earlier option that is the same in everything. */
  sameAs?: number;
};

/** The data often lists a name twice, for example with another spice level. By dish id. */
export function optionsOf(dishes: Dish[]): Map<string, Option> {
  const options = new Map<string, Option>();
  for (const same of byName(dishes)) {
    if (same.length === 1) continue;
    const differs = FACTS.filter((fact) => new Set(same.map((dish) => dish[fact])).size > 1);
    const contents = same.map((dish) => JSON.stringify({ ...dish, id: "" }));
    same.forEach(({ id }, index) => {
      const first = contents.indexOf(contents[index]!);
      options.set(id, {
        number: index + 1,
        of: same.length,
        differs,
        ...(first < index && { sameAs: first + 1 }),
      });
    });
  }
  return options;
}

/**
 * The data has no sections, so a section is a dish in all its sizes. The order stays, but dishes
 * with the same name stand together.
 */
export function sectionsOf(dishes: Dish[]): Section[] {
  const sections = new Map<string, Dish[]>();
  for (const dish of dishes) {
    const name = dish.name.replace(SIZE, "");
    sections.set(name, [...(sections.get(name) ?? []), dish]);
  }
  return [...sections].map(([name, dishes]) => ({ name, dishes: byName(dishes).flat() }));
}

/** Why this user may not eat the dish. Empty if they may. */
export function foodReasons(dish: Dish): string[] {
  return dish.blocked_reasons
    .filter(({ code }) => !ABOUT_THE_PLACE.includes(code))
    .map(({ message }) => message);
}

/** Every word has to be somewhere in the name, so "dosa mas" finds Masala Dosa. */
export function searchMenu(dishes: Dish[], text: string): Dish[] {
  const words = text.toLowerCase().split(/\s+/);
  return dishes.filter(({ name }) => words.every((word) => name.toLowerCase().includes(word)));
}
