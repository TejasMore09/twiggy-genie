"use client";

import { ChevronRight } from "lucide-react";
import Link from "next/link";
import { useState } from "react";

import { ErrorText } from "@/components/form";
import { OpenGroups } from "@/components/open-groups";
import { SignedInOnly, useSession } from "@/components/session";
import { Problem, Waiting } from "@/components/states";
import { Button, buttonVariants } from "@/components/ui/button";
import { useLoaded } from "@/components/use-loaded";
import { ApiError, request, type Order, type OrderPage } from "@/lib/api";
import { progressOf } from "@/lib/chat";
import { useNow } from "@/lib/use-now";
import { dayAndTimeOf, dishesOf, ORDER_STATUS, rupees } from "@/lib/words";

export function OrdersPage() {
  return (
    <SignedInOnly>
      {() => (
        <>
          <OpenGroups />
          <Orders />
        </>
      )}
    </SignedInOnly>
  );
}

function Orders() {
  const { value: page, setValue: setPage, error, retry } = useLoaded<OrderPage>("/api/orders");
  // The arrival of the last order that is still on its way. Until then the list moves on.
  const ends = page?.orders.map(({ timeline }) => timeline.at(-1)!.at) ?? [];
  const now = useNow(ends.toSorted((a, b) => Date.parse(a) - Date.parse(b)).at(-1));
  if (error) return <Problem message={error.message} onRetry={retry} />;
  if (!page) return <Waiting />;
  if (page.orders.length === 0) {
    return (
      <div className="flex flex-col items-start gap-4">
        <p>You have not ordered anything yet.</p>
        <Link href="/" className={buttonVariants()}>
          Ask Genie for something
        </Link>
      </div>
    );
  }
  const isActive = (order: Order) => progressOf(order, now).minutesLeft > 0;
  const groups = [
    { title: "On the way to you", orders: page.orders.filter(isActive) },
    { title: "Earlier", orders: page.orders.filter((order) => !isActive(order)) },
  ];
  return (
    <>
      {groups.map(
        ({ title, orders }) =>
          orders.length > 0 && (
            <section key={title} aria-label={title} className="flex flex-col gap-3">
              <h2 className="text-xl font-bold">{title}</h2>
              <ul className="flex flex-col gap-3">
                {orders.map((order) => (
                  <Row key={order.id} order={order} now={now} />
                ))}
              </ul>
            </section>
          ),
      )}
      {page.next_before && (
        <More
          before={page.next_before}
          onLoaded={(more) => setPage({ ...more, orders: [...page.orders, ...more.orders] })}
        />
      )}
    </>
  );
}

function Row({ order, now }: { order: Order; now: number }) {
  const { status, minutesLeft } = progressOf(order, now);
  return (
    <li className="relative flex items-center gap-3 rounded-xl border bg-card p-4 hover:bg-muted has-focus-visible:outline-2 has-focus-visible:outline-offset-2 has-focus-visible:outline-primary">
      <div className="flex min-w-0 flex-1 flex-col gap-0.5">
        <h3 className="font-sans font-semibold">
          {/* The link covers the whole row, and a screen reader hears only the name. */}
          <Link
            href={`/orders/${order.id}`}
            className="flex min-h-11 items-center outline-none after:absolute after:inset-0"
          >
            {order.restaurant.name}
          </Link>
        </h3>
        <p className="text-sm wrap-anywhere">{dishesOf(order)}</p>
        <p className="text-sm">
          <span className="font-semibold">{ORDER_STATUS[status]}</span>
          {minutesLeft > 0 && `, ${minutesLeft} min left`}
        </p>
        <p className="text-sm text-muted-foreground">
          {dayAndTimeOf(order.placed_at)} · {rupees(order.total)}
        </p>
      </div>
      <ChevronRight aria-hidden className="size-5 shrink-0 text-muted-foreground" />
    </li>
  );
}

function More({ before, onLoaded }: { before: string; onLoaded: (page: OrderPage) => void }) {
  const { logInAgain } = useSession();
  const [isBusy, setIsBusy] = useState(false);
  const [problem, setProblem] = useState("");
  const load = async () => {
    setIsBusy(true);
    setProblem("");
    try {
      onLoaded(await request<OrderPage>("GET", `/api/orders?before=${encodeURIComponent(before)}`));
    } catch (error) {
      if (!(error instanceof ApiError)) throw error;
      if (error.code === "NOT_AUTHENTICATED") return logInAgain();
      setProblem(error.message);
    } finally {
      setIsBusy(false);
    }
  };
  return (
    <div className="flex flex-col items-start gap-3">
      {problem && <ErrorText role="alert">{problem}</ErrorText>}
      <Button variant="outline" disabled={isBusy} onClick={() => void load()}>
        {isBusy ? "Loading" : "Show older orders"}
      </Button>
    </div>
  );
}
