"use client";

import { MapPin, Minus, Plus, Star, ThumbsDown, ThumbsUp, Trash2, TriangleAlert } from "lucide-react";
import { useState } from "react";

import { useCart } from "@/components/cart-state";
import { ErrorText } from "@/components/form";
import { useSession } from "@/components/session";
import { Button } from "@/components/ui/button";
import type { ApiError, Dish, VegType, Vote } from "@/lib/api";
import type { Fact } from "@/lib/menu";
import { containsText, rupees, SPICE, toYou, uncheckedText, VEG_TYPES } from "@/lib/words";

const SHAPES: Record<VegType, { colour: string; shape: React.ReactNode }> = {
  veg: { colour: "text-veg", shape: <circle cx="8" cy="8" r="3.5" /> },
  egg: { colour: "text-muted-foreground", shape: <ellipse cx="8" cy="8" rx="2.6" ry="4" /> },
  nonveg: { colour: "text-nonveg", shape: <path d="M8 4l4.2 7.5H3.8z" /> },
};

/** Three shapes and a word, so nobody has to tell the colours apart. */
export function VegMark({ type }: { type: VegType }) {
  const { colour, shape } = SHAPES[type];
  return (
    <span className="inline-flex items-center gap-1.5">
      <svg viewBox="0 0 16 16" aria-hidden className={`size-4 shrink-0 fill-current ${colour}`}>
        <rect x="1" y="1" width="14" height="14" rx="2" fill="none" stroke="currentColor" />
        {shape}
      </svg>
      {VEG_TYPES[type]}
    </span>
  );
}

/** Short facts in one line, such as "Veg · Medium · 4.6 stars". */
export function Facts({ children }: { children: React.ReactNode[] }) {
  return (
    <ul className="flex flex-wrap gap-x-3 gap-y-0.5 text-sm text-muted-foreground">
      {children.filter(Boolean).map((fact, index) => (
        <li key={index}>{fact}</li>
      ))}
    </ul>
  );
}

export function Rating({ value, of }: { value: number; of: string }) {
  return (
    <span className="inline-flex items-center gap-1">
      <Star aria-hidden className="size-3.5" />
      {value.toFixed(1)}
      <span className="sr-only"> of 5 stars for the {of}</span>
    </span>
  );
}

/** The user's own opinion of a dish. It never replaces the public rating next to it. */
export function OwnVote({ vote }: { vote: Vote }) {
  const Icon = vote === "up" ? ThumbsUp : ThumbsDown;
  return (
    <span className="inline-flex items-center gap-1 font-medium text-primary">
      <Icon aria-hidden className="size-3.5" />
      {vote === "up" ? "You liked it" : "You didn’t like it"}
    </span>
  );
}

/** Next to the name of a restaurant, wherever a card shows one. */
export function PlaceFacts({
  rating,
  yours,
  km,
}: {
  rating?: number;
  /** The average of the user's own stars. */
  yours?: number | null;
  km?: number | null;
}) {
  return (
    <Facts>
      {rating != null && <Rating value={rating} of="restaurant" />}
      {yours != null && <span className="font-medium text-primary">You: {yours} of 5</span>}
      {km != null && (
        <span className="inline-flex items-center gap-1">
          <MapPin aria-hidden className="size-3.5" />
          {km.toFixed(1)} km away
        </span>
      )}
    </Facts>
  );
}

/** What a dish costs, how long it takes and what it is like. */
export function DishFacts({
  dish,
  minutes,
  differs = [],
}: {
  dish: Pick<Dish, "price" | "veg_type" | "spice_level" | "rating"> & {
    your_vote?: Vote | null;
    allergens?: string[] | null;
  };
  /** Null if the restaurant does not deliver here. */
  minutes: number | null;
  /** What tells this dish apart from others with its name. */
  differs?: Fact[];
}) {
  const contains = containsText(dish.allergens);
  const mark = (fact: Fact) => (differs.includes(fact) ? "font-bold text-foreground" : undefined);
  return (
    <>
      <p className="font-medium">
        <span className={mark("price")}>{rupees(dish.price)}</span>
        {minutes !== null && (
          <>
            , <span className={mark("prep_minutes")}>{minutes} min</span>
          </>
        )}
      </p>
      <Facts>
        <VegMark type={dish.veg_type} />
        <span className={mark("spice_level")}>{spice(dish.spice_level)}</span>
        <span className={mark("rating")}>
          <Rating value={dish.rating} of="dish" />
        </span>
        {dish.your_vote && <OwnVote vote={dish.your_vote} />}
      </Facts>
      {contains && <p className="text-sm">{contains}</p>}
      <UncheckedAllergens />
    </>
  );
}

/**
 * An allergy that no menu tracks, such as sesame. It is read here and not passed in, so that no
 * page with dishes can forget it.
 */
function UncheckedAllergens() {
  const { session } = useSession();
  const text =
    session.status === "signed-in" && uncheckedText(session.account.profile.unverified_allergens);
  if (!text) return null;
  return (
    <p className="flex items-start gap-1.5 text-sm font-medium">
      <TriangleAlert aria-hidden className="mt-0.5 size-4 shrink-0 text-warning" />
      <span className="min-w-0 wrap-anywhere">{text}</span>
    </p>
  );
}

export function spice(level: number): string {
  return SPICE[level] ?? `Spice level ${level}`;
}

/** Changes how many of a dish are in the cart. Below 1 the dish is gone. */
export function Quantity({
  dishId,
  ...props
}: {
  dishId: string;
  name: string;
  onRemoved?: () => void;
}) {
  const { quantityOf, setQuantity } = useCart();
  return (
    <Stepper
      quantity={quantityOf(dishId)}
      onChange={(quantity) => setQuantity(dishId, quantity)}
      {...props}
    />
  );
}

/** One less, the number, one more. For the cart, and for the own dishes in a group order. */
export function Stepper({
  quantity,
  onChange,
  name,
  onRemoved,
}: {
  quantity: number;
  onChange: (quantity: number) => void;
  name: string;
  onRemoved?: () => void;
}) {
  const isLast = quantity <= 1;
  return (
    <div
      role="group"
      aria-label={`How many ${name}`}
      className="flex shrink-0 items-center rounded-lg border border-input bg-card"
    >
      <button
        type="button"
        aria-label={isLast ? `Remove ${name}` : "One less"}
        onClick={() => {
          onChange(quantity - 1);
          if (isLast) onRemoved?.();
        }}
        className="grid size-11 place-items-center rounded-lg -outline-offset-2 hover:bg-muted"
      >
        {isLast ? <Trash2 aria-hidden className="size-4" /> : <Minus aria-hidden className="size-4" />}
      </button>
      <span aria-live="polite" className="min-w-6 text-center font-medium tabular-nums">
        {quantity}
      </span>
      <button
        type="button"
        aria-label="One more"
        disabled={quantity >= 50}
        onClick={() => onChange(quantity + 1)}
        className="grid size-11 place-items-center rounded-lg -outline-offset-2 hover:bg-muted disabled:opacity-60"
      >
        <Plus aria-hidden className="size-4" />
      </button>
    </div>
  );
}

/** Puts a dish into the cart. A cart holds dishes of one restaurant, so it may ask first. */
export function useAdd(dishId: string, onAdded: () => void, quantity = 1) {
  const { add } = useCart();
  const [isAdding, setIsAdding] = useState(false);
  const [error, setError] = useState<ApiError | null>(null);
  const tryAdd = async (replaceCart = false) => {
    setIsAdding(true);
    const problem = await add(dishId, replaceCart, quantity);
    setError(problem);
    setIsAdding(false);
    if (!problem) onAdded();
  };
  return { tryAdd, isAdding, error, dismiss: () => setError(null) };
}

export function AddProblem({ tryAdd, isAdding, error, dismiss }: ReturnType<typeof useAdd>) {
  const { cart } = useCart();
  if (error?.code !== "CART_RESTAURANT_CONFLICT") {
    return <div role="alert">{error && <ErrorText>{toYou(error.reason)}</ErrorText>}</div>;
  }
  return (
    <div role="alert" className="flex flex-col gap-3 rounded-lg bg-muted p-3">
      <p>
        Your cart has dishes from {cart?.restaurant?.name ?? "another restaurant"}, and an order can
        only be from one.
      </p>
      <div className="flex flex-wrap gap-2">
        <Button disabled={isAdding} onClick={() => tryAdd(true)}>
          Start a new cart
        </Button>
        <Button variant="outline" onClick={dismiss}>
          Keep my cart
        </Button>
      </div>
    </div>
  );
}
