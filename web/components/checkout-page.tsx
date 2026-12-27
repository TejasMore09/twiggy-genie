"use client";

import { Plus } from "lucide-react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useRef, useState } from "react";

import { AddressForm } from "@/components/addresses";
import { CartBill, CartLines, CartWarnings } from "@/components/cart";
import { useCart } from "@/components/cart-state";
import { Announcer, Failure, Progress } from "@/components/chat";
import { Confirmation } from "@/components/chat-cards";
import { useChat } from "@/components/chat-state";
import { PlaceFacts } from "@/components/dish";
import { Choice, focusWhenShown, FormError } from "@/components/form";
import { CartOffer } from "@/components/offer";
import { SignedInOnly, useSession } from "@/components/session";
import { Problem, Waiting } from "@/components/states";
import { Button, buttonVariants } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { useLoaded } from "@/components/use-loaded";
import { useSave } from "@/components/use-save";
import { request, type Address, type PaymentMethod } from "@/lib/api";
import { last } from "@/lib/chat";
import { rupees } from "@/lib/words";

/**
 * A second view of the chat with Genie: "Review order" and "Confirm" send the same two messages as
 * the buttons there. So there is one way to place an order, and no language model takes part.
 */
export function CheckoutPage() {
  return (
    <SignedInOnly>
      {({ profile }) => <Checkout preference={profile.payment_preference} />}
    </SignedInOnly>
  );
}

function Checkout({ preference }: { preference: PaymentMethod }) {
  const { send } = useChat();
  const [step, setStep] = useState<"start" | "review" | "back">("start");
  const [payment, setPayment] = useState(preference);
  if (step === "review") return <Review onBack={() => setStep("back")} />;
  return (
    <div
      ref={step === "back" ? focusWhenShown : undefined}
      tabIndex={-1}
      className="flex flex-col gap-4 outline-none"
    >
      <Choices
        payment={payment}
        onPayment={setPayment}
        onReview={() => {
          setStep("review");
          send({ action: "preview", payment_method: payment });
        }}
      />
    </div>
  );
}

function Choices({
  payment,
  onPayment,
  onReview,
}: {
  payment: PaymentMethod;
  onPayment: (method: PaymentMethod) => void;
  onReview: () => void;
}) {
  const { cart, lines, problem, refresh } = useCart();
  const { isBusy, isLoading, secondsBlocked } = useChat();
  const addresses = useAddresses();
  const dishes = useRef<HTMLElement>(null);
  if (!cart) return problem ? <Problem message={problem} onRetry={refresh} /> : <Waiting />;
  const { restaurant } = cart;
  if (lines.length === 0 || !restaurant) {
    return (
      <div className="flex flex-col items-start gap-4">
        <p>Your cart is empty.</p>
        <Link href="/explore" className={buttonVariants()}>
          Find something to eat
        </Link>
      </div>
    );
  }
  return (
    <>
      <Card ref={dishes} tabIndex={-1} title="Your dishes" className="outline-none">
        <div>
          <h2 className="text-lg font-bold">{restaurant.name}</h2>
          <PlaceFacts rating={restaurant.rating} km={restaurant.distance_km} />
        </div>
        <CartLines onRemoved={() => dishes.current?.focus()} />
        <Link
          href={`/explore/${restaurant.id}`}
          className="flex min-h-11 items-center gap-1.5 self-start font-medium text-primary"
        >
          <Plus aria-hidden className="size-5" />
          Add more from this restaurant
        </Link>
      </Card>
      <AddressPicker {...addresses} />
      <Card title="Payment">
        <fieldset className="flex flex-col gap-2">
          <legend className="mb-2 text-lg font-bold">How to pay</legend>
          <p>Demo: no real payment. We never ask for a UPI ID or a card number.</p>
          <div className="grid gap-2 sm:grid-cols-2">
            {PAYMENTS.map(([method, name]) => (
              <Choice
                key={method}
                type="radio"
                name="payment"
                value={method}
                label={name}
                checked={payment === method}
                onChange={() => onPayment(method)}
              />
            ))}
          </div>
        </fieldset>
      </Card>
      <CartOffer />
      <Card title="Bill">
        <CartWarnings cart={cart} />
        <CartBill cart={cart} />
        {cart.eta_minutes !== null && <p>Arrives in about {cart.eta_minutes} min</p>}
        <Button
          disabled={isBusy || isLoading || secondsBlocked > 0 || addresses.isBusy}
          focusableWhenDisabled
          onClick={onReview}
        >
          {secondsBlocked > 0
            ? `Try again in ${secondsBlocked} s`
            : `Review order, ${rupees(cart.total)}`}
        </Button>
        <p className="text-center text-sm text-muted-foreground">
          Nothing is ordered until you confirm.
        </p>
      </Card>
    </>
  );
}

const PAYMENTS: [PaymentMethod, string][] = [
  ["pay_on_delivery", "Pay on delivery"],
  ["upi_demo", "UPI demo"],
];

/** The address book, and the address that food goes to. A choice is saved at once. */
function useAddresses() {
  const { refresh } = useSession();
  const { refresh: refreshCart } = useCart();
  const { value: list, setValue, error, retry } = useLoaded<Address[]>("/api/addresses");
  // Shown until the server has answered. With the arrow keys, several can follow quickly.
  const [chosen, setChosen] = useState<string | null>(null);
  const newest = useRef("");
  const saving = useSave(async () => {
    try {
      let id = "";
      while (id !== newest.current) {
        id = newest.current;
        await request("POST", `/api/addresses/${id}/use`);
      }
      setValue((all) => all && all.map((entry) => ({ ...entry, is_default: entry.id === id })));
      // The time, the distance and the warnings depend on the address.
      await Promise.all([refresh(), refreshCart()]);
    } finally {
      setChosen(null);
    }
  });
  const deliverTo = (id: string) => {
    newest.current = id;
    setChosen(id);
    void saving.submit();
  };
  return {
    list,
    loading: { error, retry },
    saving,
    isBusy: saving.isBusy,
    chosen: chosen ?? list?.find(({ is_default }) => is_default)?.id,
    deliverTo,
    add: (address: Address) => {
      setValue((all) => all && [...all, address]);
      deliverTo(address.id);
    },
  };
}

type Addresses = ReturnType<typeof useAddresses>;

function AddressPicker({ list, loading, saving, chosen, deliverTo, add }: Addresses) {
  const { session } = useSession();
  // Everybody uses the same demo accounts, and the server refuses to change them.
  const isDemo = session.status === "signed-in" && session.account.is_demo;
  const [isAdding, setIsAdding] = useState(false);
  const box = useRef<HTMLElement>(null);
  const close = () => {
    setIsAdding(false);
    box.current?.focus();
  };
  let content;
  if (loading.error) {
    content = <Problem message={loading.error.message} onRetry={loading.retry} />;
  } else if (!list) {
    content = <Waiting />;
  } else {
    content = (
      <>
        <div role="radiogroup" aria-label="Deliver to" className="flex flex-col gap-2">
          {list.map(({ id, label, address_line, locality, city }) => (
            <Choice
              key={id}
              type="radio"
              name="address"
              value={id}
              label={label}
              detail={`${address_line}, ${locality}, ${city}`}
              checked={chosen === id}
              onChange={() => deliverTo(id)}
            />
          ))}
        </div>
        <FormError error={saving.error} secondsLeft={saving.secondsLeft} />
        {isAdding && (
          <AddressForm
            onClose={close}
            onSaved={async (address) => {
              add(address);
              close();
            }}
          />
        )}
        {!isAdding && !isDemo && (
          <Button variant="outline" className="self-start" onClick={() => setIsAdding(true)}>
            <Plus aria-hidden />
            Add an address
          </Button>
        )}
      </>
    );
  }
  return (
    <Card ref={box} tabIndex={-1} title="Delivery" className="outline-none">
      <h2 className="text-lg font-bold">Deliver to</h2>
      {content}
    </Card>
  );
}

/** What Genie answers to "Review order", and after "Confirm" the way to the order. */
function Review({ onBack }: { onBack: () => void }) {
  const { turns, isBusy } = useChat();
  const router = useRouter();
  const newest = turns.at(-1);
  const orderId = newest?.status === "done" && last(newest, "order.updated")?.order.id;
  useEffect(() => {
    // Not "push": the way back from the order would lead to the checkout of an empty cart.
    if (orderId) router.replace(`/orders/${orderId}`);
  }, [orderId, router]);
  if (!newest) return null;
  const { input, status } = newest;
  // Until "Confirm" is answered, the card with its button stays.
  const isConfirming = status !== "done" && input && "action" in input && input.action === "confirm";
  const shown = isConfirming ? turns.at(-2) : newest;
  const preview = shown && last(shown, "preview")?.preview;
  return (
    <div
      ref={focusWhenShown}
      tabIndex={-1}
      role="group"
      aria-label="Review your order"
      className="flex flex-col gap-4 outline-none"
    >
      {orderId ? (
        <p className="text-lg font-medium">Your order is placed. Here it comes.</p>
      ) : (
        <>
          {shown?.text && <p>{shown.text}</p>}
          {preview && <Confirmation preview={preview} onBack={onBack} />}
          {(!isConfirming || status === "lost") && (
            <Progress key={newest.id} turn={newest} text="Checking your order" />
          )}
          {status === "failed" && <Failure turn={newest} isLast />}
          {!preview && (
            <Button variant="outline" className="self-start" disabled={isBusy} onClick={onBack}>
              Back
            </Button>
          )}
        </>
      )}
      <Announcer turns={turns} />
    </div>
  );
}
