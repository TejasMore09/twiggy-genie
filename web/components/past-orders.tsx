"use client";

import Link from "next/link";
import { useState } from "react";

import { RateOrder } from "@/components/rate-order";
import { OrderAgain } from "@/components/reorder";
import type { Order } from "@/lib/api";
import { rememberSkippedRating, skippedRating } from "@/lib/skipped-rating";
import { dishesOf } from "@/lib/words";

/** Old orders on the home page. One tap puts their dishes in the cart, and orders nothing. */
export function OrdersAgain({ orders }: { orders: Order[] }) {
  return (
    <section aria-labelledby="again" className="flex flex-col gap-3">
      <h2 id="again" className="text-xl font-bold">
        Order again
      </h2>
      <ul className="flex flex-col gap-3">
        {orders.map((order) => (
          <li key={order.id} className="flex flex-col gap-3 rounded-xl border bg-card p-4">
            <div>
              <h3 className="font-sans font-semibold">
                <Link
                  href={`/orders/${order.id}`}
                  className="inline-flex min-h-11 items-center underline underline-offset-4"
                >
                  {order.restaurant.name}
                </Link>
              </h3>
              <p className="text-sm wrap-anywhere">{dishesOf(order)}</p>
            </div>
            <OrderAgain order={order} isOneOfMany />
          </li>
        ))}
      </ul>
    </section>
  );
}

/** Asks once about the last order. "Not now" counts for this order, also after a reload. */
export function RateLast({ order: arrived }: { order: Order }) {
  const [order, setOrder] = useState(arrived);
  const [wasSkipped] = useState(() => skippedRating() === arrived.id);
  if (wasSkipped) return null;
  return (
    <section
      aria-label="Your last order"
      className="flex flex-col gap-2 rounded-xl border bg-card p-4"
    >
      <p className="text-sm wrap-anywhere text-muted-foreground">
        {order.restaurant.name}: {dishesOf(order)}
      </p>
      <RateOrder
        order={order}
        onRated={setOrder}
        canSkip
        onSkip={() => rememberSkippedRating(order.id)}
      />
    </section>
  );
}
