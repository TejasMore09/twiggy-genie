import type { Allergen, Diet, Order, OrderStatus, PaymentMethod, VegType } from "./api.ts";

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

/** Null for a dish from a chat that was saved before cards showed this. */
export function containsText(allergens: string[] | null | undefined): string | null {
  if (!allergens) return null;
  if (allergens.length === 0) return "No listed allergens";
  const names = allergens.map((name) => (ALLERGENS[name as Allergen] ?? name).toLowerCase());
  return `Contains ${names.join(", ")}`;
}

/** On every dish, for an allergy that the menus do not track. Null if there is none. */
export function uncheckedText(unverified: string[]): string | null {
  if (unverified.length === 0) return null;
  const names = new Intl.ListFormat("en-GB").format(unverified);
  return `Not checked for ${names}. Ask the restaurant.`;
}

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

export const PAYMENT_METHODS: Record<PaymentMethod, string> = {
  pay_on_delivery: "Pay on delivery",
  upi_demo: "UPI",
};

/** The API writes its reasons for an assistant: "exceeds the user's budget". */
export function toYou(reason: string): string {
  return reason
    .replaceAll("the user is", "you are")
    .replaceAll("the user's", "your")
    .replaceAll("The user's", "Your")
    .replaceAll("for the user", "for you");
}

export function count(number: number, word: string, plural = `${word}s`): string {
  return `${number} ${number === 1 ? word : plural}`;
}

/** "2 x Masala Dosa, 1 x Filter Coffee" */
export function dishesOf(order: Order): string {
  return order.items.map(({ quantity, name }) => `${quantity} x ${name}`).join(", ");
}

/** "7:42 pm", in the time zone of the device. */
export function timeOf(date: string): string {
  return new Date(date).toLocaleTimeString("en-IN", { hour: "numeric", minute: "2-digit" });
}

/** "24 Dec, 7:42 pm", and with the year if it is not this one. */
export function dayAndTimeOf(date: string): string {
  const isThisYear = new Date(date).getFullYear() === new Date().getFullYear();
  const day = new Date(date).toLocaleDateString("en-IN", {
    day: "numeric",
    month: "short",
    ...(!isThisYear && { year: "numeric" }),
  });
  return `${day}, ${timeOf(date)}`;
}

/** "24 Mar 2027" */
export function dayOf(date: string): string {
  return new Date(date).toLocaleDateString("en-IN", {
    day: "numeric",
    month: "short",
    year: "numeric",
  });
}

/** "+919876543210" as "+91 98765 43210" */
export function phoneNumber(phone: string): string {
  return phone.replace(/^(\+91)(\d{5})(\d{5})$/, "$1 $2 $3");
}

/** "1:05" */
export function countdown(seconds: number): string {
  return `${Math.floor(seconds / 60)}:${String(seconds % 60).padStart(2, "0")}`;
}

export function rupees(amount: number): string {
  return `₹${amount.toLocaleString("en-IN")}`;
}
