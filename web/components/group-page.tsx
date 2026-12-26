"use client";

import { Info, Plus, Share2 } from "lucide-react";
import Link from "next/link";
import { useCallback, useEffect, useRef, useState } from "react";

import { AskFirst } from "@/components/ask-first";
import { useCart } from "@/components/cart-state";
import { CopyButton } from "@/components/copy-button";
import { AddProblem, DishFacts, Stepper } from "@/components/dish";
import { ErrorText } from "@/components/form";
import { SignedInOnly, useSession } from "@/components/session";
import { Problem, Waiting } from "@/components/states";
import { Button, buttonVariants } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { useLoaded } from "@/components/use-loaded";
import { ApiError, request, type ClosedGroup, type Dish, type Group, type GroupMenu } from "@/lib/api";
import { followGroup, groupStatus, isGroupOver, joinLink, ownQuantity } from "@/lib/group";
import { foodReasons, optionsOf, searchMenu, sectionsOf, type Option } from "@/lib/menu";
import { count, rupees, timeOf, toYou } from "@/lib/words";

export function GroupPage({ id }: { id: string }) {
  return (
    <>
      <h1 className="text-3xl font-bold">Group order</h1>
      <SignedInOnly>{() => <Loaded id={id} />}</SignedInOnly>
    </>
  );
}

function Loaded({ id }: { id: string }) {
  const { value, error, retry } = useLoaded<Group>(`/api/groups/${encodeURIComponent(id)}`);
  // An address that was cut off is not an id at all.
  if (error?.code === "NOT_FOUND" || error?.code === "INVALID_INPUT") return <Gone />;
  if (error) return <Problem message={error.message} onRetry={retry} />;
  return value ? <Details initial={value} /> : <Waiting />;
}

function Gone() {
  return (
    <div className="flex flex-col items-start gap-4">
      <p>This group order does not exist, or you are not part of it. Ask your friend for the link.</p>
      <Link href="/orders" className={buttonVariants()}>
        See your orders
      </Link>
    </div>
  );
}

/** A group that is kept up to date for as long as it is on the page. */
function useLiveGroup(initial: Group) {
  const { logInAgain } = useSession();
  const [group, setGroup] = useState(initial);
  const [state, setState] = useState<"live" | "lost" | "gone">("live");
  const { id } = initial;
  const isOver = isGroupOver(group);
  useEffect(() => {
    if (isOver) return;
    const page = new AbortController();
    const onGroup = (now: Group) => {
      setState("live");
      setGroup(now);
    };
    followGroup(id, { onGroup, onLost: () => setState("lost") }, page.signal).catch((error) => {
      if (!(error instanceof ApiError)) throw error;
      if (error.code === "NOT_AUTHENTICATED") void logInAgain();
      else setState("gone");
    });
    return () => page.abort();
  }, [id, isOver, logInAgain]);
  return { group, show: setGroup, state: isOver ? "live" : state };
}

/** The taps on the user's own dishes. They count at once and are saved one after another. */
function useOwnDishes(group: Group, show: (group: Group) => void) {
  const { logInAgain } = useSession();
  const [wanted, setWanted] = useState<ReadonlyMap<string, number>>(new Map());
  const [problem, setProblem] = useState<{ dishId: string; text: string } | null>(null);
  const waiting = useRef(new Map<string, number>());
  const isSaving = useRef(false);

  const save = async () => {
    if (isSaving.current) return;
    isSaving.current = true;
    for (const taps = waiting.current; taps.size > 0; ) {
      const [dishId, quantity] = taps.entries().next().value!;
      const path = `/api/groups/${group.id}/items`;
      let failed: ApiError | null = null;
      try {
        show(await request<Group>("PUT", path, { dish_id: dishId, quantity }));
      } catch (error) {
        if (!(error instanceof ApiError)) throw error;
        failed = error;
      }
      // Tapped again in the meantime: the newer number is sent next.
      if (!failed && taps.get(dishId) !== quantity) continue;
      taps.delete(dishId);
      setWanted(new Map(taps));
      if (failed?.code === "NOT_AUTHENTICATED") void logInAgain();
      else if (failed) setProblem({ dishId, text: toYou(failed.reason) });
    }
    isSaving.current = false;
  };

  return {
    problem,
    quantityOf: (dishId: string) => wanted.get(dishId) ?? ownQuantity(group, dishId),
    setQuantity: (dishId: string, quantity: number) => {
      setProblem(null);
      waiting.current.set(dishId, quantity);
      setWanted(new Map(waiting.current));
      void save();
    },
  };
}

type OwnDishes = ReturnType<typeof useOwnDishes>;

function Details({ initial }: { initial: Group }) {
  const { group, show, state } = useLiveGroup(initial);
  const own = useOwnDishes(group, show);
  const [skipped, setSkipped] = useState<ClosedGroup["skipped"]>([]);
  const status = useRef<HTMLElement>(null);
  // The button that was pressed is gone, so the new status gets the focus.
  const focusStatus = useCallback(() => status.current?.focus(), []);
  const { restaurant, host_name, is_host, rules_text, warnings, code } = group;
  const isOpen = group.status === "open";
  if (state === "gone") return <Gone />;
  return (
    <>
      <Card ref={status} tabIndex={-1} title="Group order status" className="outline-none">
        <div>
          <h2 className="text-xl font-bold">{restaurant.name}</h2>
          <p>
            {is_host ? "You invited your friends" : `${host_name} invited you`}
            {isOpen && `. Open until ${timeOf(group.expires_at)}`}
          </p>
        </div>
        <p role="status" className="font-medium">
          {groupStatus(group)}
        </p>
        <p>
          Food rules for this order: <strong className="wrap-anywhere">{rules_text}</strong>
        </p>
        {warnings.map(({ code, message }) => (
          <p key={code} className="flex gap-2 rounded-lg bg-muted p-3">
            <Info aria-hidden className="mt-0.5 size-5 shrink-0 text-primary" />
            {toYou(message)}
          </p>
        ))}
        {skipped.length > 0 && (
          <div>
            <p className="font-medium">Left out:</p>
            <ul className="flex flex-col gap-1 text-sm">
              {skipped.map(({ name, reason }) => (
                <li key={name}>
                  <span className="font-medium">{name}</span>: {toYou(reason)}
                </li>
              ))}
            </ul>
          </div>
        )}
        <div role="status">
          {state === "lost" && <p className="text-sm">Connection lost. Connecting again…</p>}
        </div>
        {is_host && group.status === "closed" && (
          <Link href="/checkout" className={buttonVariants({ className: "self-start" })}>
            Go to checkout
          </Link>
        )}
        {is_host && group.status === "ordered" && (
          <Link href="/orders" className={buttonVariants({ className: "self-start" })}>
            See your orders
          </Link>
        )}
      </Card>
      {isOpen && code && <Invite code={code} place={restaurant.name} />}
      <Chosen group={group} />
      {isOpen && is_host && (
        <HostButtons
          group={group}
          onClosed={(closed) => {
            show(closed.group);
            setSkipped(closed.skipped);
            focusStatus();
          }}
          onCancelled={(cancelled) => {
            show(cancelled);
            focusStatus();
          }}
        />
      )}
      {isOpen && <Dishes id={group.id} own={own} />}
    </>
  );
}

function Invite({ code, place }: { code: string; place: string }) {
  const link = joinLink(window.location.origin, code);
  const share = () => {
    // Closing the sheet of the phone without a choice is also reported as an error.
    navigator.share({ text: `Choose your food with me at ${place}:`, url: link }).catch(() => {});
  };
  return (
    <Card title="Invite friends">
      <h2 className="text-lg font-bold">Invite friends</h2>
      <p>Everybody who has this link can join, so send it only to people you know.</p>
      <p className="rounded-md bg-muted p-3 text-sm break-all">{link}</p>
      <div className="flex flex-wrap gap-2">
        {"share" in navigator && (
          <Button onClick={share}>
            <Share2 aria-hidden />
            Share the link
          </Button>
        )}
        <CopyButton text={link} label="Copy the link" />
      </div>
    </Card>
  );
}

/** What everybody has chosen, by person. */
function Chosen({ group: { members, total } }: { group: Group }) {
  return (
    <Card title="What everybody has chosen">
      <h2 className="text-lg font-bold">{count(members.length, "person", "people")}</h2>
      <ul className="flex flex-col divide-y">
        {members.map(({ name, is_you, is_host, items, total }, index) => (
          // Two friends can have the same first name.
          <li key={index} className="flex flex-col gap-1 py-3 first:pt-0 last:pb-0">
            <div className="flex justify-between gap-4">
              <h3 className="font-sans font-semibold wrap-anywhere">
                {name}
                {is_you ? " (you)" : is_host ? " (orders for everybody)" : ""}
              </h3>
              {total > 0 && <p>{rupees(total)}</p>}
            </div>
            {items.length === 0 ? (
              <p className="text-sm text-muted-foreground">Nothing chosen yet</p>
            ) : (
              <ul className="text-sm">
                {items.map((item) => (
                  <li key={item.dish_id}>
                    {item.quantity} x {item.name}
                  </li>
                ))}
              </ul>
            )}
          </li>
        ))}
      </ul>
      <p className="flex justify-between gap-4 border-t pt-3 font-bold">
        <span>Together</span>
        <span>{rupees(total)}</span>
      </p>
    </Card>
  );
}

function HostButtons({
  group,
  onClosed,
  onCancelled,
}: {
  group: Group;
  onClosed: (closed: ClosedGroup) => void;
  onCancelled: (group: Group) => void;
}) {
  const { logInAgain } = useSession();
  const cart = useCart();
  const [isBusy, setIsBusy] = useState(false);
  const [error, setError] = useState<ApiError | null>(null);
  // State changes with the next render, and a double tap is faster than that.
  const isSending = useRef(false);

  const close = async (replaceCart = false) => {
    if (isSending.current) return;
    isSending.current = true;
    setIsBusy(true);
    setError(null);
    try {
      await cart.saved();
      const body = { replace_cart: replaceCart };
      const closed = await request<ClosedGroup>("POST", `/api/groups/${group.id}/close`, body);
      cart.show(closed.cart);
      onClosed(closed);
    } catch (problem) {
      if (!(problem instanceof ApiError)) throw problem;
      if (problem.code === "NOT_AUTHENTICATED") return logInAgain();
      setError(problem);
    } finally {
      isSending.current = false;
      setIsBusy(false);
    }
  };

  return (
    <Card title="Finish">
      <p>This puts all dishes in your cart. You see the total before anything is ordered.</p>
      <Button
        className="self-start"
        disabled={isBusy || group.total === 0}
        focusableWhenDisabled
        onClick={() => void close()}
      >
        {isBusy ? "Adding" : "Put everything in my cart"}
      </Button>
      <AddProblem tryAdd={close} isAdding={isBusy} error={error} dismiss={() => setError(null)} />
      <div className="flex">
        <AskFirst
          label="Cancel group order"
          of="for everybody"
          question="Cancel this group order for everybody? This cannot be undone."
          yes="Yes, cancel it"
          no="Keep it"
          onYes={async () => {
            onCancelled(await request<Group>("POST", `/api/groups/${group.id}/cancel`));
          }}
        />
      </div>
    </Card>
  );
}

function Dishes({ id, own }: { id: string; own: OwnDishes }) {
  const { value: menu, error, retry } = useLoaded<GroupMenu>(`/api/groups/${id}/menu`);
  const [text, setText] = useState("");
  if (error) return <Problem message={error.message} onRetry={retry} />;
  if (!menu) return <Waiting />;
  const found = searchMenu(menu.dishes, text);
  const allowed = found.filter((dish) => foodReasons(dish).length === 0);
  const blocked = found.filter((dish) => foodReasons(dish).length > 0);
  const options = optionsOf(menu.dishes.filter((dish) => foodReasons(dish).length === 0));
  const isClosed = menu.dishes.some((dish) => !dish.orderable && foodReasons(dish).length === 0);
  return (
    <section aria-label="Choose your dishes" className="flex flex-col gap-4">
      <h2 className="text-2xl font-bold">Choose your dishes</h2>
      {isClosed && <p>The restaurant is closed right now, so nothing can be added.</p>}
      <Input
        type="search"
        aria-label="Search in this menu"
        placeholder="Search in this menu"
        autoComplete="off"
        value={text}
        onChange={(event) => setText(event.target.value)}
      />
      <p role="status" className="sr-only">
        {text && `${count(found.length, "dish", "dishes")} found`}
      </p>
      {found.length === 0 && <p>Nothing on this menu is called “{text}”.</p>}
      {sectionsOf(allowed).map((section) => (
        <section key={section.name} aria-label={section.name} className="flex flex-col">
          <h3 className="font-heading text-xl font-bold">{section.name}</h3>
          <ul className="flex flex-col divide-y">
            {section.dishes.map((dish) => (
              <Row key={dish.id} dish={dish} option={options.get(dish.id)} own={own} />
            ))}
          </ul>
        </section>
      ))}
      {blocked.length > 0 && (
        <details className="rounded-xl border bg-card px-4">
          <summary className="flex min-h-14 items-center font-medium">
            {count(blocked.length, "dish does", "dishes do")} not fit the food rules
          </summary>
          <ul className="flex flex-col divide-y border-t">
            {blocked.map((dish) => (
              <li key={dish.id} className="py-3">
                <p className="font-medium">{dish.name}</p>
                {foodReasons(dish).map((reason) => (
                  <p key={reason} className="text-sm text-muted-foreground">
                    {toYou(reason)}
                  </p>
                ))}
              </li>
            ))}
          </ul>
        </details>
      )}
    </section>
  );
}

function Row({ dish, option, own }: { dish: Dish; option?: Option; own: OwnDishes }) {
  // Add turns into the counter and back, so the focus moves to the dish itself.
  const box = useRef<HTMLLIElement>(null);
  const focus = () => box.current?.focus();
  const name = option ? `${dish.name}, option ${option.number}` : dish.name;
  const quantity = own.quantityOf(dish.id);
  return (
    <li ref={box} tabIndex={-1} className="flex flex-col gap-2 py-3 outline-none">
      <div className="flex items-center justify-between gap-3">
        <div className="flex min-w-0 flex-col gap-1">
          <h4 className="font-sans font-semibold">{dish.name}</h4>
          {option && (
            <p className="text-sm font-semibold text-primary">
              Option {option.number} of {option.of}
              {option.sameAs && `, the same as option ${option.sameAs}`}
            </p>
          )}
          <DishFacts dish={dish} minutes={null} differs={option?.differs} />
        </div>
        {quantity > 0 ? (
          <Stepper
            quantity={quantity}
            onChange={(wanted) => own.setQuantity(dish.id, wanted)}
            name={name}
            onRemoved={focus}
          />
        ) : (
          dish.orderable && (
            <Button
              variant="outline"
              aria-label={`Add ${name}`}
              onClick={() => {
                own.setQuantity(dish.id, 1);
                focus();
              }}
              className="px-4"
            >
              <Plus aria-hidden />
              Add
            </Button>
          )
        )}
      </div>
      <div role="alert">
        {own.problem?.dishId === dish.id && <ErrorText>{own.problem.text}</ErrorText>}
      </div>
    </li>
  );
}
