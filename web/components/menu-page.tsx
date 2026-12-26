"use client";

import { ChevronLeft, Info, Plus } from "lucide-react";
import Link from "next/link";
import { useRef, useState } from "react";

import { BesideCart } from "@/components/cart";
import { useCart } from "@/components/cart-state";
import { CuisineDrawing } from "@/components/cuisines";
import { AddProblem, DishFacts, PlaceFacts, Quantity, useAdd } from "@/components/dish";
import { OfferNote } from "@/components/offer";
import { SignedInOnly } from "@/components/session";
import { StartGroup } from "@/components/start-group";
import { Problem, Waiting } from "@/components/states";
import { Button, buttonVariants } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { useLoaded } from "@/components/use-loaded";
import type { Dish, Menu } from "@/lib/api";
import { foodReasons, optionsOf, searchMenu, sectionsOf, type Option } from "@/lib/menu";
import { count, toYou } from "@/lib/words";

export function MenuPage({ id }: { id: string }) {
  return (
    <SignedInOnly className="mx-auto w-full max-w-3xl px-4 py-10">
      {() => (
        <BesideCart>
          <div className="mx-auto flex w-full max-w-3xl min-w-0 flex-1 flex-col gap-6 px-4 py-6 sm:px-6">
            <Link
              href="/explore"
              className="-ml-1 flex min-h-11 items-center gap-1 self-start rounded-md pr-2 font-medium text-primary"
            >
              <ChevronLeft aria-hidden className="size-5" />
              All restaurants
            </Link>
            <Loaded id={id} />
          </div>
        </BesideCart>
      )}
    </SignedInOnly>
  );
}

function Loaded({ id }: { id: string }) {
  const { value, error, retry } = useLoaded<Menu>(`/api/restaurants/${encodeURIComponent(id)}/menu`);
  if (value) return <Details menu={value} />;
  return (
    <>
      <h1 className="text-3xl font-bold">Restaurant</h1>
      {error?.code === "RESTAURANT_NOT_FOUND" ? (
        <div className="flex flex-col items-start gap-4">
          <p>There is no such restaurant.</p>
          <Link href="/explore" className={buttonVariants()}>
            See all restaurants
          </Link>
        </div>
      ) : error ? (
        <Problem message={error.message} onRetry={retry} />
      ) : (
        <Waiting />
      )}
    </>
  );
}

function Details({ menu: { restaurant, dishes, warnings } }: { menu: Menu }) {
  const [text, setText] = useState("");
  const found = searchMenu(dishes, text);
  const allowed = found.filter((dish) => foodReasons(dish).length === 0);
  const blocked = found.filter((dish) => foodReasons(dish).length > 0);
  // From the whole menu, so the numbers stay the same during a search.
  const options = optionsOf(dishes.filter((dish) => foodReasons(dish).length === 0));
  return (
    <>
      <div className="flex items-center gap-4">
        <CuisineDrawing name={restaurant.cuisine} />
        <div className="flex min-w-0 flex-col gap-1">
          <h1 className="text-3xl font-bold">{restaurant.name}</h1>
          <p>
            {restaurant.summary}, {restaurant.open_hours}
          </p>
          <PlaceFacts
            rating={restaurant.rating}
            yours={restaurant.your_rating}
            km={restaurant.distance_km}
          />
          <OfferNote offer={restaurant.offer} />
        </div>
      </div>
      {warnings.length > 0 && (
        <ul className="flex flex-col gap-2">
          {warnings.map(({ code, message }) => (
            <li key={code} className="flex gap-2 rounded-lg bg-muted p-3">
              <Info aria-hidden className="mt-0.5 size-5 shrink-0 text-primary" />
              {code === "RESTAURANT_CLOSED"
                ? "Closed right now. You can read the menu, but not order from it."
                : toYou(message)}
            </li>
          ))}
        </ul>
      )}
      {/* A closed restaurant, or one in another city, cannot deliver to the host. */}
      {restaurant.is_open && restaurant.travel_minutes !== null && (
        <StartGroup restaurantId={restaurant.id} />
      )}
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
      {allowed.length === 0 && blocked.length > 0 && (
        <p>None of these dishes fits your food rules.</p>
      )}
      {sectionsOf(allowed).map((section) => (
        <section key={section.name} aria-label={section.name} className="flex flex-col">
          <h2 className="text-xl font-bold">{section.name}</h2>
          <ul className="flex flex-col divide-y">
            {section.dishes.map((dish) => (
              <Row key={dish.id} dish={dish} option={options.get(dish.id)} />
            ))}
          </ul>
        </section>
      ))}
      {blocked.length > 0 && (
        <details className="rounded-xl border bg-card px-4">
          <summary className="flex min-h-14 items-center font-medium">
            {count(blocked.length, "dish does", "dishes do")} not fit your food rules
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
    </>
  );
}

function Row({ dish, option }: { dish: Dish; option?: Option }) {
  const { quantityOf } = useCart();
  // Add turns into the counter and back, so the focus moves to the dish itself.
  const box = useRef<HTMLLIElement>(null);
  const focus = () => box.current?.focus();
  const adding = useAdd(dish.id, focus);
  const name = option ? `${dish.name}, option ${option.number}` : dish.name;
  return (
    <li ref={box} tabIndex={-1} className="flex flex-col gap-2 py-3 outline-none">
      <div className="flex items-center justify-between gap-3">
        <div className="flex min-w-0 flex-col gap-1">
          <h3 className="font-sans font-semibold">{dish.name}</h3>
          {option && (
            <p className="text-sm font-semibold text-primary">
              Option {option.number} of {option.of}
              {option.sameAs && `, the same as option ${option.sameAs}`}
            </p>
          )}
          <DishFacts dish={dish} minutes={dish.eta_minutes} differs={option?.differs} />
        </div>
        {dish.orderable &&
          (quantityOf(dish.id) > 0 ? (
            <Quantity dishId={dish.id} name={name} onRemoved={focus} />
          ) : (
            <Button
              variant="outline"
              aria-label={`Add ${name}`}
              disabled={adding.isAdding}
              focusableWhenDisabled
              onClick={() => adding.tryAdd()}
              className="px-4"
            >
              <Plus aria-hidden />
              {adding.isAdding ? "Adding" : "Add"}
            </Button>
          ))}
      </div>
      <AddProblem {...adding} />
    </li>
  );
}
