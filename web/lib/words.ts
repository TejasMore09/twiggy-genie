import type { Allergen, Diet } from "./api.ts";

/** What the API's words are called on the screen. A new word in the API is a type error here. */
export const DIETS: Record<Diet, { name: string; detail: string }> = {
  veg: { name: "Vegetarian", detail: "No meat, fish or egg" },
  eggetarian: { name: "Eggetarian", detail: "Vegetarian, and egg is fine" },
  jain: { name: "Jain", detail: "Only dishes marked Jain-friendly" },
  nonveg: { name: "Non-vegetarian", detail: "Everything" },
};

export const ALLERGENS: Record<Allergen, string> = {
  dairy: "Dairy",
  egg: "Egg",
  fish: "Fish",
  gluten: "Gluten",
  peanut: "Peanut",
  shellfish: "Shellfish",
  soy: "Soy",
  tree_nut: "Tree nuts",
};

export function rupees(amount: number): string {
  return `₹${amount.toLocaleString("en-IN")}`;
}
