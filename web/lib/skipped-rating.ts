/** The last order that the user did not want to rate. Home does not ask about it again. */
const KEY = "twiggy-skipped-rating";

export function skippedRating(): string | null {
  try {
    return localStorage.getItem(KEY);
  } catch {
    return null;
  }
}

export function rememberSkippedRating(orderId: string) {
  try {
    localStorage.setItem(KEY, orderId);
  } catch {
    // Without storage it asks again next time.
  }
}
