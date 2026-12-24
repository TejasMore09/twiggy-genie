"use client";

import { BadgePercent } from "lucide-react";
import { useRef, useState } from "react";

import { useCart } from "@/components/cart-state";
import { ErrorText } from "@/components/form";
import { Button } from "@/components/ui/button";
import type { Offer } from "@/lib/api";
import { cn } from "@/lib/utils";
import { rupees, toYou } from "@/lib/words";

/** The offer of a restaurant, wherever one is shown. */
export function OfferNote({ offer }: { offer: Offer | null }) {
  if (!offer) return null;
  return (
    <p className="flex gap-1.5 text-sm font-semibold text-primary">
      <BadgePercent aria-hidden className="mt-0.5 size-4 shrink-0" />
      {offer.title}, from {rupees(offer.min_total)}
    </p>
  );
}

/** The offer for this cart. It is only used after a tap, and never by itself. */
export function CartOffer() {
  const { cart, chooseOffer } = useCart();
  const [isBusy, setIsBusy] = useState(false);
  const [problem, setProblem] = useState("");
  const box = useRef<HTMLElement>(null);
  const offer = cart?.offer ?? cart?.available_offers[0];
  if (!cart || !offer) return null;
  const isUsed = cart.offer !== null;
  const change = async () => {
    setIsBusy(true);
    const error = await chooseOffer(isUsed ? null : offer.code);
    setProblem(error ? toYou(error.reason) : "");
    setIsBusy(false);
    // An offer that needs more in the cart has no button once it is removed.
    if (!offer.applies) box.current?.focus();
  };
  let detail = `Add ${rupees(offer.missing_amount)} more to use it.`;
  if (offer.applies) detail = `${isUsed ? "You save" : "Would save you"} ${rupees(offer.discount)}.`;
  return (
    <section
      ref={box}
      tabIndex={-1}
      aria-label="Offer"
      className={cn(
        "flex flex-col gap-2 rounded-lg border border-dashed border-input p-3 outline-none",
        isUsed && "border-solid border-primary bg-muted",
      )}
    >
      <div className="flex items-center gap-3">
        <BadgePercent aria-hidden className="size-6 shrink-0 text-primary" />
        <div role="status" className="min-w-0 flex-1">
          <p className="font-semibold">{offer.title}</p>
          <p className="text-sm">{detail}</p>
        </div>
        {(isUsed || offer.applies) && (
          <Button
            variant="outline"
            className="px-4"
            aria-label={`${isUsed ? "Remove" : "Use"} the offer ${offer.title}`}
            disabled={isBusy}
            focusableWhenDisabled
            onClick={() => void change()}
          >
            {isUsed ? "Remove" : "Use"}
          </Button>
        )}
      </div>
      <div role="alert" className="empty:hidden">
        {problem && <ErrorText>{problem}</ErrorText>}
      </div>
    </section>
  );
}
