import type { City, Diet, SignUpInput } from "./api.ts";

export type SignUpField =
  "email" | "password" | "name" | "diet" | "otherAllergens" | "budget" | "city" | "address";
export type Problems = Partial<Record<SignUpField, string>>;

const EMAIL = /^[^@\s]+@[^@\s]+\.[^@\s]+$/;
const ALLERGEN = /^[\p{L}\p{M}\p{N}_ -]{1,40}$/u;
const MAX_ALLERGENS = 20;
const MAX_BUDGET = 1_000_000;

export function emailProblem(email: string): string | undefined {
  if (!email) return "Enter your email.";
  if (!EMAIL.test(email) || email.length > 254) return "This does not look like an email address.";
}

/**
 * Reads the sign-up form. The API checks everything again; this only puts each message next to
 * its field, and does it without a request.
 */
export function readSignUp(form: FormData): { input: SignUpInput; problems: Problems } {
  const text = (name: string) => String(form.get(name) ?? "").trim();
  const others = text("otherAllergens")
    .split(",")
    .map((word) => word.trim())
    .filter(Boolean);
  const allergens = [...form.getAll("allergens").map(String), ...others];
  const budget = text("budget");
  const input: SignUpInput = {
    email: text("email"),
    // Not trimmed: a space can be a part of a password.
    password: String(form.get("password") ?? ""),
    profile: {
      display_name: text("name"),
      diet: text("diet") as Diet,
      allergens,
      budget: budget ? Number(budget) : null,
      city: text("city") as City,
      locality: text("locality"),
      address_line: text("address"),
    },
  };

  const problems: Problems = {};
  const email = emailProblem(input.email);
  if (email) problems.email = email;
  // The API counts characters, and an emoji is one. `length` would count it as two.
  if ([...input.password].length < 8) problems.password = "Use at least 8 characters.";
  if (!input.profile.display_name) problems.name = "Enter your name.";
  if (!input.profile.diet) problems.diet = "Choose what you eat.";
  if (others.some((word) => !ALLERGEN.test(word)))
    problems.otherAllergens = "Use only words, separated by commas.";
  else if (allergens.length > MAX_ALLERGENS)
    problems.otherAllergens = `Name at most ${MAX_ALLERGENS} allergens.`;
  if (budget && !(/^\d+$/.test(budget) && Number(budget) >= 1 && Number(budget) <= MAX_BUDGET))
    problems.budget = "Enter whole rupees, such as 500.";
  if (!input.profile.city) problems.city = "Choose your city.";
  if (!input.profile.address_line) problems.address = "Enter your address.";
  return { input, problems };
}
