import type { Cart } from "./api.ts";
import { rupees } from "./words.ts";

/** What has changed in the cart, for the short note above the cart bar. Null if nothing has. */
export function cartNews(before: Cart, after: Cart): string | null {
  // After an order, or when the last dish is taken out, the bar itself goes away.
  if (after.items.length === 0) return null;
  const old = new Map(before.items.map((line) => [line.dish_id, line]));
  const now = new Map(after.items.map((line) => [line.dish_id, line]));
  const added = after.items.filter(({ dish_id }) => !old.has(dish_id));
  const gone = before.items.filter(({ dish_id }) => !now.has(dish_id));
  const changed = after.items.filter(({ dish_id, quantity }) => {
    const line = old.get(dish_id);
    return line && line.quantity !== quantity;
  });
  const total = `Total ${rupees(after.total)}`;
  if (added.length + gone.length + changed.length === 0) {
    if (after.discount === before.discount) return null;
    return after.discount > 0 ? `You save ${rupees(after.discount)}. ${total}` : total;
  }
  const [first] = added;
  if (added.length === 1 && gone.length === 1) {
    return `${first!.name} instead of ${gone[0]!.name}. ${total}`;
  }
  if (first) {
    const others = added.length > 1 ? ` and ${added.length - 1} more` : "";
    return `Added ${first.quantity} x ${first.name}${others}. ${total}`;
  }
  if (gone.length > 0) return `Removed ${gone[0]!.name}. ${total}`;
  return `Now ${changed[0]!.quantity} x ${changed[0]!.name}. ${total}`;
}
