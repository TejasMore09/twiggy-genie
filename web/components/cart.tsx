"use client";

import { Drawer } from "@base-ui/react/drawer";
import { Info, ShoppingBag, X } from "lucide-react";
import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { useEffect, useRef, useState } from "react";

import { Bill } from "@/components/bill";
import { useCart } from "@/components/cart-state";
import { useChat } from "@/components/chat-state";
import { Facts, PlaceFacts, Quantity, spice, VegMark } from "@/components/dish";
import { ErrorText } from "@/components/form";
import { CartOffer } from "@/components/offer";
import { Starters } from "@/components/starters";
import { Problem, Waiting } from "@/components/states";
import { buttonVariants } from "@/components/ui/button";
import type { Cart, CartLine } from "@/lib/api";
import { cn } from "@/lib/utils";
import { count, rupees, toYou } from "@/lib/words";

function itemsIn(cart: Cart): number {
  return cart.items.reduce((sum, { quantity }) => sum + quantity, 0);
}

/** The cart next to the page, on a wide screen. */
function CartPanel() {
  return (
    <aside
      aria-labelledby="cart-title"
      className="hidden w-88 shrink-0 border-l bg-card lg:block"
    >
      <div className="sticky top-0 flex h-dvh flex-col gap-4 overflow-y-auto p-5">
        <h2 id="cart-title" className="text-xl font-bold">
          Your cart
        </h2>
        <CartContent />
      </div>
    </aside>
  );
}

/** On a wide screen, the cart is next to the page and changes with it. */
export function BesideCart({ children }: { children: React.ReactNode }) {
  return (
    <div className="flex flex-1">
      {children}
      <CartPanel />
    </div>
  );
}

const NEWS_MS = 2500;

/** Says what has just changed. It goes away by itself, and nothing in it can be tapped. */
function CartNews({ seen }: { seen: number }) {
  const { news } = useCart();
  const [oldId, setOldId] = useState(seen);
  const isNew = news !== null && news.id > oldId;
  useEffect(() => {
    if (!news) return;
    const timer = setTimeout(() => setOldId(news.id), NEWS_MS);
    return () => clearTimeout(timer);
  }, [news]);
  return (
    <div role="status" className="pointer-events-none absolute inset-x-0 bottom-full lg:hidden">
      {isNew && (
        <p
          key={news.id}
          className="mx-auto mb-2 w-fit max-w-full animate-arrive rounded-lg bg-foreground px-4 py-2 text-center text-sm font-medium text-background shadow-lg"
        >
          {news.text}
        </p>
      )}
    </div>
  );
}

/** On a phone: a bar with items and total. It opens the cart as a sheet from below. */
export function CartBar() {
  const { cart, news } = useCart();
  const [isOpen, setIsOpen] = useState(false);
  // What was new on the page before is not new on this one.
  const [seen] = useState(news?.id ?? 0);
  const items = cart ? itemsIn(cart) : 0;
  // The sheet stays open when its last dish is taken out.
  if (!cart || (items === 0 && !isOpen)) return null;
  return (
    <Drawer.Root open={isOpen} onOpenChange={setIsOpen}>
      <CartNews seen={seen} />
      <Drawer.Trigger className="flex min-h-12 items-center justify-between gap-4 rounded-lg border border-primary bg-muted px-4 font-medium lg:hidden">
        <span key={news?.id} className="flex animate-pop items-center gap-2 tabular-nums">
          <ShoppingBag aria-hidden className="size-5 text-primary" />
          {count(items, "item")}, {rupees(cart.total)}
        </span>
        <span className="text-primary">View cart</span>
      </Drawer.Trigger>
      <Drawer.Portal>
        <Drawer.Backdrop className="fixed inset-0 z-20 bg-black/50 opacity-[calc(1-var(--drawer-swipe-progress))] transition-opacity duration-200 data-ending-style:opacity-0 data-starting-style:opacity-0 data-swiping:duration-0" />
        <Drawer.Viewport className="fixed inset-0 z-20 flex items-end justify-center">
          {/* Always the same height. If it grew with a note, the buttons would move away under the
              finger, and the next tap would miss or hit another dish. */}
          <Drawer.Popup className="flex h-[80dvh] w-full max-w-2xl transform-[translateY(var(--drawer-swipe-movement-y))] flex-col rounded-t-xl bg-card outline-none transition-transform duration-200 data-ending-style:transform-[translateY(100%)] data-starting-style:transform-[translateY(100%)] data-swiping:duration-0">
            <div aria-hidden className="mx-auto mt-2 h-1 w-10 rounded-full bg-input" />
            <div className="flex items-center justify-between px-5 pt-1">
              <Drawer.Title className="text-xl font-bold">Your cart</Drawer.Title>
              <Drawer.Close
                aria-label="Close the cart"
                className="-mr-3 grid size-11 place-items-center rounded-lg hover:bg-muted"
              >
                <X aria-hidden className="size-5" />
              </Drawer.Close>
            </div>
            <Drawer.Content className="flex min-h-0 flex-1 flex-col gap-4 overflow-y-auto overscroll-contain px-5 pt-2 pb-[calc(1.25rem+env(safe-area-inset-bottom))]">
              <CartContent onLeave={() => setIsOpen(false)} />
            </Drawer.Content>
          </Drawer.Popup>
        </Drawer.Viewport>
      </Drawer.Portal>
    </Drawer.Root>
  );
}

function CartContent({ onLeave }: { onLeave?: () => void }) {
  const { cart, lines, problem, refresh } = useCart();
  const { isBusy, send } = useChat();
  const router = useRouter();
  const pathname = usePathname();
  const box = useRef<HTMLDivElement>(null);
  const ask = (message: string) => {
    onLeave?.();
    if (pathname !== "/") router.push("/");
    send({ message });
  };
  let content;
  if (!cart) {
    content = problem ? <Problem message={problem} onRetry={refresh} /> : <Waiting />;
  } else if (lines.length === 0) {
    content = (
      <>
        <p className="text-muted-foreground">
          Nothing here yet. Tell Genie what you feel like, or tap Add on a dish.
        </p>
        <Starters onChoose={ask} disabled={isBusy} />
      </>
    );
  } else {
    content = (
      <>
        <div className="flex flex-col gap-0.5">
          <p className="text-lg font-semibold">{cart.restaurant?.name}</p>
          <PlaceFacts rating={cart.restaurant?.rating} km={cart.restaurant?.distance_km} />
          <p className="text-sm text-muted-foreground">
            {cart.eta_minutes !== null && `${cart.eta_minutes} min to `}
            {cart.delivery_address.address_line}, {cart.delivery_address.locality}
          </p>
        </div>
        {/* The button that was pressed goes away with its line, so the focus needs a new place. */}
        <CartLines onRemoved={() => box.current?.focus()} />
        <CartOffer />
        <Summary cart={cart} onLeave={onLeave} />
      </>
    );
  }
  return (
    <div ref={box} tabIndex={-1} className="flex flex-1 flex-col gap-4 outline-none">
      {content}
      <div role="alert" className="empty:hidden">
        {cart && problem && <ErrorText>{toYou(problem)}</ErrorText>}
      </div>
    </div>
  );
}

function Summary({ cart, onLeave }: { cart: Cart; onLeave?: () => void }) {
  return (
    <div className="mt-auto flex flex-col gap-4">
      <CartWarnings cart={cart} />
      <CartBill cart={cart} />
      <Link href="/checkout" onClick={onLeave} className={cn(buttonVariants(), "w-full")}>
        Checkout
      </Link>
      <p className="text-center text-sm text-muted-foreground">
        Nothing is ordered until you confirm.
      </p>
    </div>
  );
}

/** What the user should know about this cart before an order. */
export function CartWarnings({ cart: { warnings } }: { cart: Cart }) {
  if (warnings.length === 0) return null;
  return (
    <ul className="flex flex-col gap-2 text-sm">
      {warnings.map(({ code, message }) => (
        <li key={code} className="flex gap-2">
          <Info aria-hidden className="mt-0.5 size-4 shrink-0 text-primary" />
          {toYou(message)}
        </li>
      ))}
    </ul>
  );
}

/** Pale while a tap is being saved, because the total is then about to change. */
export function CartBill({ cart }: { cart: Cart }) {
  const { isSaving } = useCart();
  return (
    <Bill
      subtotal={cart.subtotal}
      discount={cart.discount}
      total={cart.total}
      code={cart.offer?.code}
      aria-busy={isSaving}
      className="aria-busy:opacity-60"
    />
  );
}

/** The dishes in the cart, with buttons to change how many. */
export function CartLines({ onRemoved }: { onRemoved: () => void }) {
  const { lines } = useCart();
  return (
    <ul className="flex flex-col divide-y border-y">
      {lines.map((line) => (
        <Line key={line.dish_id} line={line} onRemoved={onRemoved} />
      ))}
    </ul>
  );
}

function Line({ line, onRemoved }: { line: CartLine; onRemoved: () => void }) {
  const { dish_id, name, unit_price, veg_type, spice_level, blocked_reasons } = line;
  return (
    <li className="flex flex-col gap-2 py-3">
      <div className="flex items-center justify-between gap-3">
        <div className="flex min-w-0 flex-col gap-0.5">
          <h3 className="font-sans font-medium">{name}</h3>
          <p>{rupees(unit_price)}</p>
          <Facts>
            <VegMark type={veg_type} />
            {spice(spice_level)}
          </Facts>
        </div>
        <Quantity dishId={dish_id} name={name} onRemoved={onRemoved} />
      </div>
      {blocked_reasons.map(({ code, message }) => (
        <ErrorText key={code}>{toYou(message)} Please take it out.</ErrorText>
      ))}
    </li>
  );
}
