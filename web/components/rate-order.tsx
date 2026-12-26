"use client";

import { Star, ThumbsDown, ThumbsUp } from "lucide-react";
import { useId, useState } from "react";

import { focusWhenShown, FormError } from "@/components/form";
import { Button } from "@/components/ui/button";
import { useSave } from "@/components/use-save";
import { request, type Order, type Rating, type RatingInput, type Vote } from "@/lib/api";
import { cn } from "@/lib/utils";

const STARS = [1, 2, 3, 4, 5];

/** The user's own rating of an order that has arrived. It can be changed at any time. */
export function RateOrder({
  order,
  onRated,
  canSkip = false,
  onSkip,
}: {
  order: Order;
  onRated: (order: Order) => void;
  /** In the chat and on the home page nobody has to answer. */
  canSkip?: boolean;
  onSkip?: () => void;
}) {
  const [step, setStep] = useState<"start" | "changing" | "skipped" | "saved">("start");
  if (!order.can_rate) return null;
  if (step === "skipped") {
    return (
      <p ref={focusWhenShown} tabIndex={-1} className="text-sm outline-none">
        No problem. You can rate it later under Orders.
      </p>
    );
  }
  if (order.rating && step !== "changing") {
    return (
      <Rated
        order={order}
        rating={order.rating}
        isNew={step === "saved"}
        onChange={() => setStep("changing")}
      />
    );
  }
  return (
    <Form
      order={order}
      hasFocus={step === "changing"}
      onSkip={
        canSkip && !order.rating
          ? () => {
              setStep("skipped");
              onSkip?.();
            }
          : undefined
      }
      onSaved={(rated) => {
        setStep("saved");
        onRated(rated);
      }}
    />
  );
}

function Rated({
  order,
  rating,
  isNew,
  onChange,
}: {
  order: Order;
  rating: Rating;
  isNew: boolean;
  onChange: () => void;
}) {
  const named = (vote: Vote) =>
    order.items.filter(({ dish_id }) => rating.dishes[dish_id] === vote).map(({ name }) => name);
  const [liked, disliked] = [named("up"), named("down")];
  return (
    <div className="flex flex-col items-start gap-2">
      <div
        // The form is gone, so its result gets the focus.
        ref={isNew ? focusWhenShown : undefined}
        tabIndex={-1}
        className="flex flex-col gap-1 outline-none"
      >
        <h2 className="text-lg font-bold">
          {isNew ? "Thank you for your rating" : "Your rating"}
        </h2>
        <p className="flex items-center gap-2">
          <span aria-hidden className="flex">
            {STARS.map((star) => (
              <StarShape key={star} isFull={star <= rating.stars} className="size-5" />
            ))}
          </span>
          You: {rating.stars} of 5
        </p>
        {liked.length > 0 && <p className="text-sm">You liked {liked.join(", ")}</p>}
        {disliked.length > 0 && <p className="text-sm">You didn’t like {disliked.join(", ")}</p>}
      </div>
      <Button variant="outline" onClick={onChange}>
        Change rating
      </Button>
    </div>
  );
}

function Form({
  order,
  hasFocus,
  onSkip,
  onSaved,
}: {
  order: Order;
  hasFocus: boolean;
  onSkip?: () => void;
  onSaved: (order: Order) => void;
}) {
  const group = useId();
  const [stars, setStars] = useState(order.rating?.stars ?? 0);
  const [dishes, setDishes] = useState<Record<string, Vote>>(order.rating?.dishes ?? {});
  const { submit, error, isBusy, secondsLeft } = useSave(async () => {
    const rating: RatingInput = { stars, dishes };
    onSaved(await request<Order>("PUT", `/api/orders/${order.id}/rating`, rating));
  });
  const vote = (dishId: string, pressed: Vote) => {
    const { [dishId]: before, ...others } = dishes;
    // The same thumb once more takes it back.
    setDishes(before === pressed ? others : { ...others, [dishId]: pressed });
  };
  return (
    <form
      noValidate
      onSubmit={(event) => {
        event.preventDefault();
        void submit();
      }}
      className="flex flex-col items-start gap-3"
    >
      <fieldset
        ref={hasFocus ? focusWhenShown : undefined}
        tabIndex={-1}
        className="outline-none"
      >
        <legend className="font-heading text-lg font-bold">How was your order?</legend>
        <div className="-ml-2 flex">
          {STARS.map((star) => (
            <label
              key={star}
              className="grid size-11 cursor-pointer place-items-center rounded-lg hover:bg-muted has-focus-visible:outline-2 has-focus-visible:outline-primary"
            >
              <input
                type="radio"
                name={group}
                value={star}
                checked={star === stars}
                onChange={() => setStars(star)}
                aria-label={star === 1 ? "1 star" : `${star} stars`}
                className="sr-only appearance-none"
              />
              <StarShape isFull={star <= stars} className="size-7" />
            </label>
          ))}
        </div>
      </fieldset>
      {/* Only after the stars, so the question stays small for someone who does not answer. */}
      {stars > 0 && (
        <ul aria-label="Dishes" className="flex w-full flex-col divide-y">
          {order.items.map(({ dish_id, name }) => (
            <li key={dish_id} className="flex items-center justify-between gap-3 py-1.5">
              <span className="min-w-0">{name}</span>
              <span className="flex shrink-0 gap-1.5">
                <Thumb
                  label={`I liked ${name}`}
                  Icon={ThumbsUp}
                  isPressed={dishes[dish_id] === "up"}
                  onPress={() => vote(dish_id, "up")}
                />
                <Thumb
                  label={`I didn’t like ${name}`}
                  Icon={ThumbsDown}
                  isPressed={dishes[dish_id] === "down"}
                  onPress={() => vote(dish_id, "down")}
                />
              </span>
            </li>
          ))}
        </ul>
      )}
      <FormError error={error} secondsLeft={secondsLeft} />
      {(stars > 0 || onSkip) && (
        <div className="flex flex-wrap gap-2">
          {stars > 0 && (
            <Button type="submit" disabled={isBusy} focusableWhenDisabled>
              {isBusy ? "Saving" : "Save rating"}
            </Button>
          )}
          {onSkip && (
            <Button variant="ghost" className="px-3" disabled={isBusy} onClick={onSkip}>
              Not now
            </Button>
          )}
        </div>
      )}
    </form>
  );
}

function StarShape({ isFull, className }: { isFull: boolean; className: string }) {
  return <Star aria-hidden className={cn("text-primary", isFull && "fill-current", className)} />;
}

function Thumb({
  label,
  Icon,
  isPressed,
  onPress,
}: {
  label: string;
  Icon: typeof ThumbsUp;
  isPressed: boolean;
  onPress: () => void;
}) {
  return (
    <button
      type="button"
      aria-label={label}
      aria-pressed={isPressed}
      onClick={onPress}
      className={cn(
        "grid size-11 place-items-center rounded-lg border border-input bg-card hover:bg-muted",
        isPressed && "border-transparent bg-primary text-primary-foreground hover:bg-primary/90",
      )}
    >
      <Icon aria-hidden className="size-5" />
    </button>
  );
}
