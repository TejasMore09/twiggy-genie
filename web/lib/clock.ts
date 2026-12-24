/**
 * The time of the server. The clock of a phone can be wrong by minutes, and then a preview that is
 * still valid would look expired.
 */
let aheadMs = 0;

/** The header has whole seconds and is a moment old, so a small difference means nothing. */
const TOLERANCE_MS = 5000;

/** `date` is the Date header of any answer. */
export function noteServerTime(date: string | null): void {
  const time = Date.parse(date ?? "");
  if (Number.isNaN(time)) return;
  const difference = time - Date.now();
  aheadMs = Math.abs(difference) > TOLERANCE_MS ? difference : 0;
}

export function serverNow(): number {
  return Date.now() + aheadMs;
}
