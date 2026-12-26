"use client";

import { RotateCcw } from "lucide-react";
import Link from "next/link";
import { useRef, useState } from "react";

import { useCart } from "@/components/cart-state";
import { AddProblem } from "@/components/dish";
import { useSession } from "@/components/session";
import { Button, buttonVariants } from "@/components/ui/button";
import { ApiError, request, type Order, type Reorder } from "@/lib/api";
import { dishesOf, toYou } from "@/lib/words";

/**
 * Puts the dishes of an old order in the cart, with today's prices and food rules. It orders
 * nothing. If the cart belongs to another restaurant, it asks first.
 */
export function OrderAgain({
  order,
  isOneOfMany = false,
}: {
  order: Order;
  /** Then a screen reader also hears which order the button is for. */
  isOneOfMany?: boolean;
}) {
  const { logInAgain } = useSession();
  const cart = useCart();
  const [isAdding, setIsAdding] = useState(false);
  const [error, setError] = useState<ApiError | null>(null);
  const [skipped, setSkipped] = useState<Reorder["skipped"] | null>(null);
  // State changes with the next render, and a double tap is faster than that.
  const isSending = useRef(false);

  const tryAdd = async (replaceCart = false) => {
    if (isSending.current) return;
    isSending.current = true;
    setIsAdding(true);
    setError(null);
    setSkipped(null);
    try {
      // A tap on "one more" may still be on its way.
      await cart.saved();
      const path = `/api/orders/${encodeURIComponent(order.id)}/reorder`;
      const reply = await request<Reorder>("POST", path, { replace_cart: replaceCart });
      cart.show(reply.cart);
      setSkipped(reply.skipped);
    } catch (problem) {
      if (!(problem instanceof ApiError)) throw problem;
      if (problem.code === "NOT_AUTHENTICATED") return logInAgain();
      setError(problem);
    } finally {
      isSending.current = false;
      setIsAdding(false);
    }
  };

  // If nothing could be added, the cart is still the one from before.
  const isNothing = skipped?.length === order.items.length;
  let result = "All dishes are in your cart, at today’s prices.";
  if (isNothing) result = "None of these dishes fits your food rules today.";
  else if (skipped?.length) result = "The rest is in your cart. These do not fit your food rules:";
  return (
    // The places for messages are always there for screen readers. Empty, they take no space.
    <div className="flex flex-col items-start gap-3 [&>div:empty]:-mt-3">
      <Button
        variant="outline"
        disabled={isAdding}
        focusableWhenDisabled
        onClick={() => void tryAdd()}
      >
        <RotateCcw aria-hidden />
        {isAdding ? "Adding" : "Order again"}
        {isOneOfMany && <span className="sr-only">({dishesOf(order)})</span>}
      </Button>
      <AddProblem
        tryAdd={tryAdd}
        isAdding={isAdding}
        error={error}
        dismiss={() => setError(null)}
      />
      <div role="status" className="flex flex-col gap-2">
        {skipped && <p className="font-medium">{result}</p>}
        {skipped && skipped.length > 0 && (
          <ul className="flex flex-col gap-1 text-sm">
            {skipped.map(({ name, reason }) => (
              <li key={name}>
                <span className="font-medium">{name}</span>: {toYou(reason)}
              </li>
            ))}
          </ul>
        )}
      </div>
      {skipped && !isNothing && (
        <Link href="/checkout" className={buttonVariants()}>
          Go to checkout
        </Link>
      )}
    </div>
  );
}
