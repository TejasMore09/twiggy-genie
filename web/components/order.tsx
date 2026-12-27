"use client";

import { Check, X } from "lucide-react";
import Link from "next/link";
import { useEffect, useRef, useState } from "react";

import { PlaceFacts } from "@/components/dish";
import { ErrorText } from "@/components/form";
import { RateOrder } from "@/components/rate-order";
import { useSession } from "@/components/session";
import { Paused } from "@/components/states";
import { Button, buttonVariants } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { ApiError, request, type Order } from "@/lib/api";
import { progressOf } from "@/lib/chat";
import { followOrder, isOver } from "@/lib/follow-order";
import { useNow } from "@/lib/use-now";
import { cn } from "@/lib/utils";
import { countdown, dishesOf, ORDER_STATUS, rupees, timeOf } from "@/lib/words";

/**
 * An order that is kept up to date for as long as it is on the page. `isSaved` means that it comes
 * from an old conversation, so a delivered one may have been rated since, and is asked for once.
 */
export function useLiveOrder(initial: Order, isSaved = false) {
  const { logInAgain } = useSession();
  const [order, setOrder] = useState(initial);
  const [isLost, setIsLost] = useState(false);
  const { id } = initial;
  const isOld = isSaved && initial.status === "DELIVERED";
  const isDone = isOver(order) && !isOld;
  useEffect(() => {
    if (isDone) return;
    const page = new AbortController();
    const onOrder = (now: Order) => {
      setIsLost(false);
      setOrder(now);
    };
    followOrder(id, { onOrder, onLost: () => setIsLost(true) }, page.signal).catch((error) => {
      // For anything else, the steps still move on by the clock.
      setIsLost(false);
      if (error instanceof ApiError && error.code === "NOT_AUTHENTICATED") void logInAgain();
    });
    return () => page.abort();
  }, [id, isDone, logInAgain]);
  return { order, show: setOrder, isLost: isLost && !isDone };
}

/**
 * The status, the minutes left and every step with its time. The steps move on by themselves,
 * see `progressOf`, and also while the connection is gone.
 */
export function OrderProgress({ order, isLost }: { order: Order; isLost: boolean }) {
  const now = useNow(order.timeline.at(-1)?.at);
  const { status, minutesLeft } = progressOf(order, now);
  const reached = order.timeline.findIndex((step) => step.status === status);
  return (
    <>
      <div className="flex items-baseline justify-between gap-4">
        <h2 className="text-lg font-bold">{ORDER_STATUS[status]}</h2>
        {minutesLeft > 0 && <p className="font-medium">{minutesLeft} min left</p>}
      </div>
      {/* Read out when it changes. The minutes change too often for that. */}
      <p role="status" className="sr-only">
        {ORDER_STATUS[status]}
      </p>
      <ol className="flex flex-col">
        {order.timeline.map((step, index) => {
          const isDone = index <= reached;
          const Icon = step.status === "CANCELLED" ? X : Check;
          return (
            <li
              key={step.status}
              aria-current={index === reached ? "step" : undefined}
              className={cn(
                "relative flex min-h-9 items-center gap-3",
                // The line down to the next step.
                "not-last:after:absolute not-last:after:top-7 not-last:after:left-[9px] not-last:after:h-4 not-last:after:w-0.5",
                index < reached ? "not-last:after:bg-primary" : "not-last:after:bg-border",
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
                {isDone && <Icon aria-hidden className="size-3.5" />}
              </span>
              {ORDER_STATUS[step.status]}
              <span className="ml-auto text-sm font-normal text-muted-foreground tabular-nums">
                {!isDone && <span className="sr-only">expected at </span>}
                {timeOf(step.at)}
              </span>
            </li>
          );
        })}
      </ol>
      <div role="status">{isLost && <Paused />}</div>
    </>
  );
}

/** The status of an order inside the chat. */
export function Tracking({ order: initial }: { order: Order }) {
  const { order, show, isLost } = useLiveOrder(initial, true);
  const now = useNow(order.cancel_before);
  const { canCancel } = progressOf(order, now);
  const { delivery_address, restaurant } = order;
  return (
    <Card title="Order status" className="animate-arrive">
      <OrderProgress order={order} isLost={isLost} />
      <RateOrder order={order} onRated={show} canSkip />
      <div className="flex flex-col gap-0.5">
        <p className="font-medium">{restaurant.name}</p>
        <PlaceFacts rating={restaurant.rating} km={restaurant.distance_km} />
        <p className="text-sm">
          {dishesOf(order)}, {rupees(order.total)}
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
      <Link
        href={`/orders/${order.id}`}
        className={cn(buttonVariants({ variant: "outline" }), "self-start")}
      >
        Order details
      </Link>
      <p className="text-sm text-muted-foreground">{order.simulation_note}</p>
    </Card>
  );
}

/** Asks once more, because a cancelled order cannot come back. */
export function CancelOrder({
  order,
  onCancelled,
}: {
  order: Order;
  onCancelled: (order: Order) => void;
}) {
  const { logInAgain } = useSession();
  const now = useNow(order.cancel_before);
  const { canCancel, status } = progressOf(order, now);
  const [step, setStep] = useState<"start" | "asked" | "kept">("start");
  const [isBusy, setIsBusy] = useState(false);
  const [problem, setProblem] = useState("");
  // State changes with the next render, and a double tap is faster than that.
  const isSending = useRef(false);

  if (isOver(order) || status === "DELIVERED") return null;
  if (!canCancel) {
    return (
      <p className="text-sm">The kitchen has started, so this order can no longer be cancelled.</p>
    );
  }
  const cancel = async () => {
    if (isSending.current) return;
    isSending.current = true;
    setIsBusy(true);
    setProblem("");
    try {
      onCancelled(await request<Order>("POST", `/api/orders/${order.id}/cancel`));
    } catch (error) {
      if (!(error instanceof ApiError)) throw error;
      if (error.code === "NOT_AUTHENTICATED") return logInAgain();
      const isTooLate = error.code === "CANNOT_CANCEL";
      setProblem(isTooLate ? "The kitchen has just started, so it is too late." : error.message);
    } finally {
      isSending.current = false;
      setIsBusy(false);
    }
  };
  const seconds = Math.ceil((Date.parse(order.cancel_before) - now) / 1000);
  return (
    <div className="flex flex-col items-start gap-3">
      <p className="text-sm">
        {step === "asked"
          ? "Cancel this order? This cannot be undone."
          : "You can cancel until the kitchen starts."}
        <span className="block tabular-nums">Time left: {countdown(seconds)}</span>
      </p>
      {problem && <ErrorText role="alert">{problem}</ErrorText>}
      {step === "asked" ? (
        <div className="flex flex-wrap gap-2">
          {/* The button that had the focus is gone, and the safe one gets it. */}
          <Button autoFocus variant="outline" disabled={isBusy} onClick={() => setStep("kept")}>
            Keep my order
          </Button>
          <Button disabled={isBusy} onClick={() => void cancel()}>
            Yes, cancel it
          </Button>
        </div>
      ) : (
        <Button autoFocus={step === "kept"} variant="outline" onClick={() => setStep("asked")}>
          Cancel order
        </Button>
      )}
    </div>
  );
}
