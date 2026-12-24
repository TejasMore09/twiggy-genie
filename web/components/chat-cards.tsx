"use client";

import { Bike, Check, Clock, Info, MapPin, Plus, Sparkles, TriangleAlert } from "lucide-react";
import { useRef } from "react";

import { useCart } from "@/components/cart-state";
import { useChat } from "@/components/chat-state";
import {
  AddProblem,
  Facts,
  PlaceFacts,
  Quantity,
  Rating,
  spice,
  useAdd,
  VegMark,
} from "@/components/dish";
import { Button } from "@/components/ui/button";
import type { Order, OrderStatus } from "@/lib/api";
import {
  bestOf,
  isSameCart,
  previewState,
  progressOf,
  type Best,
  type ListedDish,
  type OfferedDish,
  type OfferedPlace,
  type OfferedRow,
  type Preview,
  type PreviewState,
} from "@/lib/chat";
import { useNow } from "@/lib/use-now";
import { cn } from "@/lib/utils";
import { ORDER_STATUS, rupees, toYou } from "@/lib/words";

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
  const pick = rows.find(({ is_pick }) => is_pick)?.dish.id;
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
            pick={pick}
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
  dishes: ListedDish[];
}) {
  const pick = dishes.find(({ is_pick }) => is_pick)?.id;
  return (
    <Card title={`Dishes of ${restaurant.name}`}>
      <div className="flex flex-col gap-1">
        <h2 className="text-lg font-bold">{restaurant.name}</h2>
        <PlaceFacts rating={restaurant.rating} km={restaurant.distance_km} />
      </div>
      <ul className="flex flex-col divide-y">
        {dishes.map((dish) => (
          <Offer key={dish.id} dish={dish} minutes={dish.eta_minutes} pick={pick} />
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
  pick,
}: {
  dish: OfferedDish;
  minutes: number;
  place?: OfferedPlace;
  best?: Best[];
  /** The dish that Genie chose from this list, if it did. */
  pick?: string;
}) {
  const { cart, quantityOf } = useCart();
  const { send, isBusy } = useChat();
  // Add turns into the counter and back, so the focus moves to the dish itself.
  const box = useRef<HTMLLIElement>(null);
  const focus = () => box.current?.focus();
  const isPick = dish.id === pick;
  // While the pick is all there is, another dish is meant instead of it. The new preview shows
  // what would be ordered then, and nothing is ordered without it.
  const pickedLine = cart?.items.length === 1 ? cart.items[0]! : null;
  const isInstead = !isPick && pick !== undefined && pickedLine?.dish_id === pick;
  const showOrder = () => {
    focus();
    if (isInstead) send({ action: "preview" });
  };
  const adding = useAdd(dish.id, showOrder, isInstead ? pickedLine.quantity : 1);
  const praise = best.join(", ");
  return (
    <li
      ref={box}
      tabIndex={-1}
      className="flex flex-col gap-1 py-3 outline-none first:pt-0 last:pb-0"
    >
      <div className="flex flex-col gap-1">
        {(isPick || praise) && (
          <div className="flex flex-wrap items-center gap-x-2 gap-y-1 text-sm font-semibold">
            {isPick && (
              <p className="flex items-center gap-1.5 rounded-full bg-primary px-2.5 py-0.5 text-primary-foreground">
                <Sparkles aria-hidden className="size-3.5" />
                Genie’s pick
              </p>
            )}
            {praise && <p className="text-primary first-letter:uppercase">{praise}</p>}
          </div>
        )}
        <h3 className="font-sans font-semibold">{dish.name}</h3>
      </div>
      <div className="flex items-end justify-between gap-3">
        <div className="flex min-w-0 flex-col gap-1">
          <p className="font-medium">
            {rupees(dish.price)}, {minutes} min
          </p>
          <Facts>
            <VegMark type={dish.veg_type} />
            {spice(dish.spice_level)}
            <Rating value={dish.rating} of="dish" />
          </Facts>
          {place && (
            <div className="flex flex-wrap items-baseline gap-x-3">
              <p className="text-sm font-medium">{place.name}</p>
              <PlaceFacts rating={place.rating} km={place.distance_km} />
            </div>
          )}
        </div>
        {quantityOf(dish.id) > 0 ? (
          <Quantity dishId={dish.id} name={dish.name} onRemoved={focus} />
        ) : (
          <Button
            variant="outline"
            aria-label={isInstead ? `Take ${dish.name} instead` : `Add ${dish.name}`}
            disabled={adding.isAdding || (isInstead && isBusy)}
            focusableWhenDisabled
            onClick={() => adding.tryAdd(isInstead)}
            className="px-4"
          >
            <Plus aria-hidden />
            {adding.isAdding ? "Adding" : isInstead ? "Add instead" : "Add"}
          </Button>
        )}
      </div>
      <AddProblem {...adding} />
    </li>
  );
}

const PREVIEW_LINES: Record<Exclude<PreviewState, "newest">, string> = {
  older: "An earlier preview",
  ordered: "Ordered",
  declined: "Not ordered",
};

/**
 * What would be ordered, and the buttons for it. The second question is the same card in amber.
 * Typing "yes" or "no" does the same as the buttons.
 */
export function Confirmation({ preview }: { preview: Preview }) {
  const { turns } = useChat();
  const state = previewState(turns, preview.confirmation_id);
  if (state === "newest") return <OpenPreview preview={preview} />;
  return (
    <p className="text-sm text-muted-foreground">
      {PREVIEW_LINES[state]}: {rupees(preview.total)}
    </p>
  );
}

function OpenPreview({ preview }: { preview: Preview }) {
  const { confirmationId, turns, isBusy, send } = useChat();
  const { cart: cartNow, isSaving } = useCart();
  const now = useNow(preview.expires_at);
  const { cart, total, eta_minutes, confirmation_id, reasons, stage } = preview;
  const secondsLeft = Math.max(0, Math.ceil((Date.parse(preview.expires_at) - now) / 1000));
  const hasChanged = isSaving || (cartNow !== null && !isSameCart(cart, cartNow));
  const isSecond = stage === 2;
  const input = turns.at(-1)?.input;
  const isPlacing = isBusy && input && "action" in input && input.action === "confirm";
  // Until an answer is complete, nobody knows whether the server still accepts this preview.
  const isOutOfDate = !isBusy && confirmationId !== confirmation_id;
  let problem;
  if (hasChanged) problem = "Your cart has changed since this preview.";
  else if (secondsLeft === 0) problem = "This preview has expired, because prices can change.";
  else if (isOutOfDate) problem = "We talked about something else since. Please look at it again.";
  const { address_line, locality, city } = cart.delivery_address;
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
      <div className="flex flex-col gap-1">
        <h2 className={isSecond ? "font-sans font-semibold" : "text-lg font-bold"}>
          {cart.restaurant?.name}
        </h2>
        <PlaceFacts rating={cart.restaurant?.rating} km={cart.restaurant?.distance_km} />
      </div>
      <Lines lines={cart.items} total={total} />
      {!isSecond && reasons.length > 0 && (
        <ul className="flex flex-col gap-1.5">
          {reasons.map(({ code, message }) => (
            <li key={code} className="flex gap-2">
              <Info aria-hidden className="mt-0.5 size-5 shrink-0 text-primary" />
              {toYou(message)}
            </li>
          ))}
        </ul>
      )}
      <ul className="flex flex-col gap-1.5 [&_svg]:mt-0.5 [&_svg]:size-5 [&_svg]:shrink-0 [&>li]:flex [&>li]:gap-2">
        <li>
          <Bike aria-hidden />
          Arrives in about {eta_minutes} min
        </li>
        <li>
          <MapPin aria-hidden />
          <span className="min-w-0 wrap-anywhere">
            <span className="sr-only">Deliver to </span>
            {address_line}, {locality}, {city}
          </span>
        </li>
        {!problem && (
          <li className="tabular-nums">
            <Clock aria-hidden />
            Valid for {clock(secondsLeft)}
          </li>
        )}
      </ul>
      {problem ? (
        <>
          <p className="font-medium">{problem}</p>
          <Button
            disabled={isBusy}
            focusableWhenDisabled
            onClick={() => send({ action: "preview" })}
          >
            Show my order again
          </Button>
        </>
      ) : (
        <div className="flex gap-2">
          <Button
            disabled={isBusy}
            focusableWhenDisabled
            onClick={() => send({ action: "confirm", confirmation_id })}
            className="min-w-0 flex-1 px-3"
          >
            {isPlacing
              ? "Placing your order"
              : `${isSecond ? "Order anyway" : "Confirm"}, ${rupees(total)}`}
          </Button>
          <Button
            variant="outline"
            disabled={isBusy}
            focusableWhenDisabled
            // Not the word "cancel": with nothing open, that could cancel the last order.
            onClick={() => send({ message: "No, don’t order" })}
          >
            Cancel
          </Button>
        </div>
      )}
      <p className="text-sm text-muted-foreground">
        Pay on delivery. This is a demo, so no real payment is taken.
      </p>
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
  const { delivery_address } = order;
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
      <div className="flex flex-col gap-0.5">
        <p className="font-medium">{order.restaurant.name}</p>
        <PlaceFacts rating={order.restaurant.rating} km={order.restaurant.distance_km} />
        <p className="text-sm">
          {order.items.map(({ quantity, name }) => `${quantity} x ${name}`).join(", ")},{" "}
          {rupees(order.total)}
        </p>
        <p className="text-sm wrap-anywhere">
          To {delivery_address.address_line}, {delivery_address.locality}, {delivery_address.city}
        </p>
      </div>
      {canCancel && (
        <p className="text-sm">
          Changed your mind? Write “cancel my order” before the kitchen starts.
        </p>
      )}
      <p className="text-sm text-muted-foreground">{order.simulation_note}</p>
    </Card>
  );
}
