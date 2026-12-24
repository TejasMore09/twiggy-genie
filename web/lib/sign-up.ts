import type { SignUpInput } from "./api.ts";
import { readPerson, readPlace, textOf, type Problems } from "./profile-form.ts";

const EMAIL = /^[^@\s]+@[^@\s]+\.[^@\s]+$/;

export function emailProblem(email: string): string | undefined {
  if (!email) return "Enter your email.";
  if (!EMAIL.test(email) || email.length > 254) return "This does not look like an email address.";
}

export function readSignUp(form: FormData): { input: SignUpInput; problems: Problems } {
  const person = readPerson(form);
  const place = readPlace(form);
  const input: SignUpInput = {
    email: textOf(form, "email"),
    // Not trimmed: a space can be a part of a password.
    password: String(form.get("password") ?? ""),
    profile: { ...person.values, ...place.values },
  };
  const problems = { ...person.problems, ...place.problems };
  const email = emailProblem(input.email);
  if (email) problems.email = email;
  // The API counts characters, and an emoji is one. `length` would count it as two.
  if ([...input.password].length < 8) problems.password = "Use at least 8 characters.";
  return { input, problems };
}
