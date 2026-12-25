"use client";

import { ChevronLeft } from "lucide-react";
import Link from "next/link";
import { useEffect, useRef } from "react";

import { Bill } from "@/components/bill";
import { PlaceFacts } from "@/components/dish";
import { CancelOrder, OrderProgress, useLiveOrder } from "@/components/order";
import { RateOrder } from "@/components/rate-order";
import { OrderAgain } from "@/components/reorder";
import { SignedInOnly } from "@/components/session";
import { Problem, Waiting } from "@/components/states";
import { buttonVariants } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { useLoaded } from "@/components/use-loaded";
import type { Order } from "@/lib/api";
import { isOver } from "@/lib/follow-order";
import { dayAndTimeOf, PAYMENT_METHODS } from "@/lib/words";

export function OrderPage({ id }: { id: string }) {
  return (
    <>
      <Link
        href="/orders"
        className="-ml-1 flex min-h-11 items-center gap-1 self-start rounded-md pr-2 font-medium text-primary"
      >
        <ChevronLeft aria-hidden className="size-5" />
        All orders
      </Link>
      <h1 className="text-3xl font-bold">Your order</h1>
      <SignedInOnly>{() => <Loaded id={id} />}</SignedInOnly>
    </>
  );
}

function Loaded({ id }: { id: string }) {
  const { value, error, retry } = useLoaded<Order>(`/api/orders/${encodeURIComponent(id)}`);
  if (error?.code === "ORDER_NOT_FOUND") {
    return (
      <div className="flex flex-col items-start gap-4">
        <p>This order does not exist, or it belongs to another account.</p>
        <Link href="/orders" className={buttonVariants()}>
          See your orders
        </Link>
      </div>
    );
  }
  if (error) return <Problem message={error.message} onRetry={retry} />;
  return value ? <Details initial={value} /> : <Waiting />;
}

function Details({ initial }: { initial: Order }) {
  const { order, show, isLost } = useLiveOrder(initial);
  const { restaurant, delivery_address: address } = order;
  const status = useRef<HTMLElement>(null);
  // The button that was pressed is gone, so the new status gets the focus.
  const hasCancelled = useRef(false);
  useEffect(() => {
    if (!hasCancelled.current) return;
    hasCancelled.current = false;
    status.current?.focus();
  }, [order]);
  return (
    <>
      <Card ref={status} tabIndex={-1} title="Order status" className="outline-none">
        <OrderProgress order={order} isLost={isLost} />
        <CancelOrder
          order={order}
          onCancelled={(cancelled) => {
            hasCancelled.current = true;
            show(cancelled);
          }}
        />
        {order.status !== "CANCELLED" && (
          <p className="text-sm text-muted-foreground">{order.simulation_note}</p>
        )}
      </Card>
      {order.can_rate && (
        <Card title="Your rating">
          <RateOrder order={order} onRated={show} />
        </Card>
      )}
      <Card title="Bill">
        <div>
          <h2 className="text-lg font-bold">{restaurant.name}</h2>
          <PlaceFacts rating={restaurant.rating} km={restaurant.distance_km} />
        </div>
        <Bill
          lines={order.items}
          subtotal={order.subtotal}
          discount={order.discount}
          total={order.total}
          code={order.offer_code}
        />
        <p className="text-sm">
          {PAYMENT_METHODS[order.payment_method]}. {order.payment_note}
        </p>
        {isOver(order) && <OrderAgain order={order} />}
      </Card>
      <Card title="Delivery">
        <h2 className="text-lg font-bold">Delivery address</h2>
        <p className="wrap-anywhere">
          {address.address_line}, {address.locality}, {address.city}
        </p>
        <p className="text-sm wrap-anywhere text-muted-foreground">
          Ordered on {dayAndTimeOf(order.placed_at)} · {order.id}
        </p>
      </Card>
    </>
  );
}
