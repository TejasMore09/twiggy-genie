import type { AddressInput, City, Diet, ProfileChange } from "./api.ts";

export type FormField =
  | "email"
  | "password"
  | "name"
  | "phone"
  | "diet"
  | "otherAllergens"
  | "budget"
  | "label"
  | "city"
  | "address";
export type Problems = Partial<Record<FormField, string>>;

const ALLERGEN = /^[\p{L}\p{M}\p{N}_ -]{1,40}$/u;
const MAX_ALLERGENS = 20;
const MAX_BUDGET = 1_000_000;
const MOBILE = /^(\+?91|0)?[6-9]\d{9}$/;

/*
 * Each function reads a part of a form. The API checks everything again; this only puts each
 * message next to its field, and does it without a request.
 */

export function textOf(form: FormData, name: string): string {
  return String(form.get(name) ?? "").trim();
}

/** The name and what the user eats, for sign-up and for the account page. */
export function readPerson(form: FormData) {
  const others = textOf(form, "otherAllergens")
    .split(",")
    .map((word) => word.trim())
    .filter(Boolean);
  const allergens = [...form.getAll("allergens").map(String), ...others];
  const budget = textOf(form, "budget");
  const values = {
    display_name: textOf(form, "name"),
    diet: textOf(form, "diet") as Diet,
    allergens,
    budget: budget ? Number(budget) : null,
  };

  const problems: Problems = {};
  if (!values.display_name) problems.name = "Enter your name.";
  if (!values.diet) problems.diet = "Choose what you eat.";
  if (others.some((word) => !ALLERGEN.test(word)))
    problems.otherAllergens = "Use only words, separated by commas.";
  else if (allergens.length > MAX_ALLERGENS)
    problems.otherAllergens = `Name at most ${MAX_ALLERGENS} allergens.`;
  if (budget && !(/^\d+$/.test(budget) && Number(budget) >= 1 && Number(budget) <= MAX_BUDGET))
    problems.budget = "Enter whole rupees, such as 500.";
  return { values, problems };
}

/** Where food goes, for sign-up and for the address book. */
export function readPlace(form: FormData) {
  const values = {
    city: textOf(form, "city") as City,
    locality: textOf(form, "locality"),
    address_line: textOf(form, "address"),
  };
  const problems: Problems = {};
  if (!values.city) problems.city = "Choose your city.";
  if (!values.address_line) problems.address = "Enter your address.";
  return { values, problems };
}

export function readProfile(form: FormData): { input: ProfileChange; problems: Problems } {
  const { values, problems } = readPerson(form);
  const phone = textOf(form, "phone");
  if (phone && !MOBILE.test(phone.replace(/[\s()-]/g, "")))
    problems.phone = "Enter an Indian mobile number with 10 digits.";
  const payment = textOf(form, "payment") as ProfileChange["payment_preference"];
  return {
    input: { ...values, phone: phone || null, payment_preference: payment },
    problems,
  };
}

export function readAddress(form: FormData): { input: AddressInput; problems: Problems } {
  const { values, problems } = readPlace(form);
  const label = textOf(form, "label");
  if (!label) problems.label = "Give it a name, such as Office.";
  return { input: { ...values, label }, problems };
}
