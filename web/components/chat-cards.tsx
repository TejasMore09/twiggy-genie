"use client";

import { Check, Clock, Plus, Star, TriangleAlert } from "lucide-react";
import { useRef } from "react";

import { useCart } from "@/components/cart-state";
import { useChat } from "@/components/chat-state";
import { AddProblem, Facts, Quantity, spice, useAdd, VegMark } from "@/components/dish";
import { Button } from "@/components/ui/button";
import type { Order, OrderStatus } from "@/lib/api";
import {
  bestOf,
  isSameCart,
  progressOf,
  type Best,
  type OfferedDish,
  type OfferedPlace,
  type OfferedRow,
  type Preview,
} from "@/lib/chat";
import { useNow } from "@/lib/use-now";
import { cn } from "@/lib/utils";
import { count, ORDER_STATUS, rupees, toYou } from "@/lib/words";

function Card({ title, className, ...props }: { title: string } & React.ComponentProps<"section">) {
  return (
    <section
      aria-label={title}
      className={cn("flex flex-col gap-3 rounded-xl border bg-card p-4", className)}
      {...props}
    />
  );
}

/** Dishes of several restaurants, side by side. */
export function Comparison({ rows }: { rows: OfferedRow[] }) {
  const best = bestOf(rows);
  return (
    <Card title="Dishes to choose from">
      <h2 className="text-lg font-bold">{rows.length} to choose from</h2>
      <ul className="flex flex-col divide-y">
        {rows.map(({ restaurant, dish, eta_minutes }) => (
          <Offer
            key={dish.id}
            dish={dish}
            minutes={eta_minutes}
            place={restaurant}
            best={best.get(dish.id)}
          />
        ))}
      </ul>
    </Card>
  );
}

export function Dishes({
  restaurant,
  dishes,
}: {
  restaurant: OfferedPlace;
  dishes: (OfferedDish & { eta_minutes: number })[];
}) {
  return (
    <Card title={`Dishes of ${restaurant.name}`}>
      <h2 className="text-lg font-bold">{restaurant.name}</h2>
      <ul className="flex flex-col divide-y">
        {dishes.map((dish) => (
          <Offer key={dish.id} dish={dish} minutes={dish.eta_minutes} />
        ))}
      </ul>
    </Card>
  );
}

function Offer({
  dish,
  minutes,
  place,
  best = [],
}: {
  dish: OfferedDish;
  minutes: number;
  place?: OfferedPlace;
  best?: Best[];
}) {
  const { quantityOf } = useCart();
  // Add turns into the counter and back, so the focus moves to the dish itself.
  const box = useRef<HTMLLIElement>(null);
  const focus = () => box.current?.focus();
  const adding = useAdd(dish.id, focus);
  const praise = best.join(", ");
  return (
    <li
      ref={box}
      tabIndex={-1}
      className="flex flex-col gap-3 py-3 outline-none first:pt-0 last:pb-0"
    >
      <div className="flex items-end justify-between gap-3">
        <div className="flex min-w-0 flex-col gap-1">
          {praise && (
            <p className="text-sm font-semibold text-primary first-letter:uppercase">{praise}</p>
          )}
          <h3 className="font-sans font-semibold">{dish.name}</h3>
          {place && <p className="text-sm">{place.name}</p>}
          <p className="font-medium">
            {rupees(dish.price)}, {minutes} min
          </p>
          <Facts>
            <VegMark type={dish.veg_type} />
            {spice(dish.spice_level)}
            <span className="inline-flex items-center gap-1">
              <Star aria-hidden className="size-3.5" />
              {dish.rating.toFixed(1)}
              <span className="sr-only"> of 5 stars</span>
            </span>
          </Facts>
        </div>
        {quantityOf(dish.id) > 0 ? (
          <Quantity dishId={dish.id} name={dish.name} onRemoved={focus} />
        ) : (
          <Button
            variant="outline"
            aria-label={`Add ${dish.name}`}
            disabled={adding.isAdding}
            focusableWhenDisabled
            onClick={() => adding.tryAdd()}
            className="px-4"
          >
            <Plus aria-hidden />
            {adding.isAdding ? "Adding" : "Add"}
          </Button>
        )}
      </div>
      <AddProblem {...adding} />
    </li>
  );
}

/**
 * What would be ordered, and the button that orders it. The second question is the same card in
 * amber. Typing "yes" does the same as the button.
 */
export function Confirmation({ preview, ordered }: { preview: Preview; ordered: boolean }) {
  const { confirmationId, turns, isBusy, send } = useChat();
  const { cart: cartNow, isSaving } = useCart();
  const isOpen = confirmationId === preview.confirmation_id;
  const now = useNow(isOpen ? preview.expires_at : undefined);
  const { cart, total, eta_minutes, confirmation_id, reasons, stage } = preview;
  if (!isOpen) {
    return (
      <p className="text-sm text-muted-foreground">
        {ordered ? "Ordered" : "An earlier preview"}: {rupees(total)}
      </p>
    );
  }

  const secondsLeft = Math.max(0, Math.ceil((Date.parse(preview.expires_at) - now) / 1000));
  const hasChanged = isSaving || (cartNow !== null && !isSameCart(cart, cartNow));
  const isSecond = stage === 2;
  const input = turns.at(-1)?.input;
  const isPlacing = isBusy && input && "action" in input && input.action === "confirm";
  const { address_line, locality } = cart.delivery_address;
  return (
    <Card
      title={isSecond ? "Please check once more" : "Your order"}
      className={cn("animate-arrive border-2", isSecond && "border-warning bg-warning-soft")}
    >
      {isSecond && (
        <div className="flex flex-col gap-2">
          <h2 className="flex items-center gap-2 text-lg font-bold">
            <TriangleAlert aria-hidden className="size-5 shrink-0 text-warning" />
            Please check once more
          </h2>
          <ul className="flex flex-col gap-1">
            {reasons.map(({ code, message }) => (
              <li key={code}>{toYou(message)}</li>
            ))}
          </ul>
        </div>
      )}
      <h2 className={isSecond ? "font-sans font-semibold" : "text-lg font-bold"}>
        {cart.restaurant?.name}
      </h2>
      <Lines lines={cart.items} total={total} />
      <p className="text-sm">
        {eta_minutes} min to {address_line}, {locality}. Pay on delivery. This is a demo, so no real
        payment is taken.
      </p>
      {hasChanged || secondsLeft === 0 ? (
        <>
          <p className="font-medium">
            {hasChanged
              ? "Your cart has changed since this preview."
              : "This preview has expired, because prices can change."}
          </p>
          <Button
            disabled={isBusy}
            focusableWhenDisabled
            onClick={() => send({ action: "preview" })}
          >
            Show my order again
          </Button>
        </>
      ) : (
        <>
          <Button
            disabled={isBusy}
            focusableWhenDisabled
            onClick={() => send({ action: "confirm", confirmation_id })}
          >
            {isPlacing
              ? "Placing your order"
              : `${isSecond ? "Order anyway" : "Place order"}, ${rupees(total)}`}
          </Button>
          <p className="flex items-center gap-1.5 text-sm">
            <Clock aria-hidden className="size-4" />
            Valid for {clock(secondsLeft)}
          </p>
        </>
      )}
    </Card>
  );
}

function clock(seconds: number): string {
  return `${Math.floor(seconds / 60)}:${String(seconds % 60).padStart(2, "0")}`;
}

function Lines({
  lines,
  total,
}: {
  lines: { dish_id: string; name: string; quantity: number; line_total: number }[];
  total: number;
}) {
  return (
    <dl className="grid grid-cols-[1fr_auto] gap-y-1.5">
      {lines.map(({ dish_id, name, quantity, line_total }) => (
        <div key={dish_id} className="contents">
          <dt>
            {quantity} x {name}
          </dt>
          <dd className="pl-6 text-right tabular-nums">{rupees(line_total)}</dd>
        </div>
      ))}
      <div className="contents text-lg font-bold">
        <dt className="border-t border-foreground/15 pt-2">Total</dt>
        <dd className="border-t border-foreground/15 pt-2 pl-6 text-right tabular-nums">
          {rupees(total)}
        </dd>
      </div>
    </dl>
  );
}

const STEPS: OrderStatus[] = [
  "PLACED",
  "ACCEPTED",
  "PREPARING",
  "OUT_FOR_DELIVERY",
  "DELIVERED",
];

/** Where the order is. The steps move on by themselves, see `progressOf`. */
export function Tracking({ order }: { order: Order }) {
  const now = useNow(order.timeline.at(-1)?.at);
  const { status, minutesLeft, canCancel } = progressOf(order, now);
  const reached = STEPS.indexOf(status);
  return (
    <Card title="Order status" className="animate-arrive">
      <div className="flex items-baseline justify-between gap-4">
        <h2 className="text-lg font-bold">{ORDER_STATUS[status]}</h2>
        {minutesLeft > 0 && <p className="font-medium">{minutesLeft} min left</p>}
      </div>
      {status !== "CANCELLED" && (
        <ol className="flex flex-col">
          {STEPS.map((step, index) => {
            const isDone = index <= reached;
            return (
              <li
                key={step}
                aria-current={index === reached ? "step" : undefined}
                className={cn(
                  "flex min-h-8 items-center gap-3",
                  !isDone && "text-muted-foreground",
                  index === reached && "font-semibold",
                )}
              >
                <span
                  className={cn(
                    "grid size-5 shrink-0 place-items-center rounded-full border border-input",
                    isDone && "border-primary bg-primary text-primary-foreground",
                  )}
                >
                  {isDone && <Check aria-hidden className="size-3.5" />}
                </span>
                {ORDER_STATUS[step]}
              </li>
            );
          })}
        </ol>
      )}
      <p className="text-sm">
        {order.restaurant.name},{" "}
        {count(
          order.items.reduce((sum, { quantity }) => sum + quantity, 0),
          "item",
        )}
        , {rupees(order.total)}
      </p>
      {canCancel && (
        <p className="text-sm">
          Changed your mind? Write “cancel my order” before the kitchen starts.
        </p>
      )}
      <p className="text-sm text-muted-foreground">{order.simulation_note}</p>
    </Card>
  );
}
