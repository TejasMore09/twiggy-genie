import type { Allergen, Diet, OrderStatus, VegType } from "./api.ts";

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

export const VEG_TYPES: Record<VegType, string> = { veg: "Veg", egg: "Egg", nonveg: "Non-veg" };

/** By spice level, 0 to 5. */
export const SPICE = ["Not spicy", "Mild", "Medium", "Spicy", "Very spicy", "Extremely spicy"];

export const ORDER_STATUS: Record<OrderStatus, string> = {
  PLACED: "Placed",
  ACCEPTED: "Accepted",
  PREPARING: "Being prepared",
  OUT_FOR_DELIVERY: "On its way",
  DELIVERED: "Delivered",
  CANCELLED: "Cancelled",
};

/** The API writes its reasons for an assistant: "exceeds the user's budget". */
export function toYou(reason: string): string {
  return reason
    .replaceAll("the user is", "you are")
    .replaceAll("the user's", "your")
    .replaceAll("The user's", "Your");
}

export function count(number: number, word: string): string {
  return `${number} ${word}${number === 1 ? "" : "s"}`;
}

export function rupees(amount: number): string {
  return `₹${amount.toLocaleString("en-IN")}`;
}
