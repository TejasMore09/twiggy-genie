import type { Dish } from "./api.ts";

/** The dataset writes sizes like this. "Veg Thali (Coastal)" is not a size. */
const SIZE = / \((Regular|Large|Combo|Special)\)$/;
/** Reasons that are about the restaurant. All others are about the user's food rules. */
const ABOUT_THE_PLACE = ["RESTAURANT_CLOSED", "OUT_OF_DELIVERY_AREA"];

export type Section = { name: string; dishes: Dish[] };

/** The data has no sections, so a section is a dish in all its sizes. The order stays. */
export function sectionsOf(dishes: Dish[]): Section[] {
  const sections = new Map<string, Dish[]>();
  for (const dish of dishes) {
    const name = dish.name.replace(SIZE, "");
    sections.set(name, [...(sections.get(name) ?? []), dish]);
  }
  return [...sections].map(([name, dishes]) => ({ name, dishes }));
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
