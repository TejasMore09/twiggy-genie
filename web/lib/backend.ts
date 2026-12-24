/**
 * Where the API is. Only for code that runs while the site is built: next.config.ts passes /api on
 * to it, and the guide for assistants shows its address.
 */
export function backendUrl(): string {
  const url = process.env.BACKEND_URL?.trim().replace(/\/+$/, "");
  if (url) return url;
  if (process.env.VERCEL) {
    throw new Error("BACKEND_URL is not set. Add it to the Vercel project settings.");
  }
  return "http://127.0.0.1:8000";
}
