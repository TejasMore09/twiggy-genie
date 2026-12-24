import { seasonScript } from "./season.ts";

/**
 * Runs in <head> before anything is painted, so a saved theme never flashes the other one, and
 * someone who is signed in does not see the welcome page while we ask the server who they are.
 */
export const THEME_KEY = "twiggy-theme";
export const RETURNING_KEY = "twiggy-returning";

export const firstPaintScript = `try {
  var root = document.documentElement, theme = localStorage.getItem("${THEME_KEY}");
  if (theme === "light" || theme === "dark") root.dataset.theme = theme;
  if (localStorage.getItem("${RETURNING_KEY}")) root.dataset.returning = "";${seasonScript}
} catch (e) {}`;

/** Only a hint for the first paint. The session cookie decides who is signed in. */
export function rememberSignedIn(signedIn: boolean): void {
  try {
    if (signedIn) localStorage.setItem(RETURNING_KEY, "1");
    else localStorage.removeItem(RETURNING_KEY);
  } catch {
    // Storage can be switched off. Then the welcome page shows for a moment.
  }
  if (!signedIn) delete document.documentElement.dataset.returning;
}
