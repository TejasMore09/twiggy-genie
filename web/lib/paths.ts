/**
 * Where to go after login. Only a path on this site is accepted: `?next=https://evil.example`
 * in a link would otherwise send a user who has just logged in to somebody else's page.
 */
export function safeNext(search: string): string {
  const next = new URLSearchParams(search).get("next");
  if (!next?.startsWith("/")) return "/";
  // Browsers read "//host" and "/\host" as another site, so the URL parser has to decide.
  const base = "https://twiggy.invalid";
  const url = URL.canParse(next, base) ? new URL(next, base) : null;
  if (url?.origin !== base) return "/";
  return url.pathname + url.search + url.hash;
}

export function withNext(path: string, next: string): string {
  return next === "/" ? path : `${path}?${new URLSearchParams({ next })}`;
}
