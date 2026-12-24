/**
 * The New Year theme. It begins and ends by itself, without a new version of the site. The script
 * in lib/first-paint.ts uses these times before the first paint, so nothing moves afterwards.
 */
export const SEASON = {
  begins: Date.parse("2026-12-24T00:00+05:30"),
  newYear: Date.parse("2027-01-01T00:00+05:30"),
  ends: Date.parse("2027-01-08T00:00+05:30"),
};
export const CONFETTI_KEY = "twiggy-confetti-2027";

/** Sets `data-season` on <html>, and `data-confetti` on the first visit of the home page. */
export const seasonScript = `
  var now = Date.now();
  if (now >= ${SEASON.begins} && now < ${SEASON.ends}) {
    root.dataset.season = now < ${SEASON.newYear} ? "before" : "after";
    if (location.pathname === "/" && !localStorage.getItem("${CONFETTI_KEY}")) {
      localStorage.setItem("${CONFETTI_KEY}", "1");
      root.dataset.confetti = "";
    }
  }`;
