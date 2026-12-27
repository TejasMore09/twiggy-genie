"use client";

import { ArrowUpRight } from "lucide-react";
import Link from "next/link";

import { useChat } from "@/components/chat-state";
import { CuisineDrawing, CuisineRail } from "@/components/cuisines";
import { GenieAvatar } from "@/components/logo";
import { NewYearBanner } from "@/components/new-year";
import { OfferNote } from "@/components/offer";
import { OrdersAgain, RateLast } from "@/components/past-orders";
import { Starters } from "@/components/starters";
import { buttonVariants } from "@/components/ui/button";
import { useLoaded } from "@/components/use-loaded";
import type { HomeView } from "@/lib/api";
import { explorePath } from "@/lib/explore";
import { cn } from "@/lib/utils";

/** Before the first message: ideas from the menu that this user can really order now. */
export function Welcome({ name }: { name: string }) {
  const { value: home, error } = useLoaded<HomeView>("/api/home");
  return (
    <div className="my-auto flex flex-col gap-7 py-6">
      <NewYearBanner />
      <div className="flex items-center gap-4">
        <GenieAvatar className="size-14 sm:size-16" />
        <div className="flex min-w-0 flex-col gap-1">
          <h1 className="text-3xl leading-tight font-bold tracking-tight wrap-anywhere sm:text-4xl">
            Hello, {name}
          </h1>
          <p className="text-lg text-muted-foreground">What do you feel like eating?</p>
        </div>
      </div>
      {home ? <Ideas home={home} /> : error ? <Fallback /> : <Loading />}
    </div>
  );
}

function Ideas({ home }: { home: HomeView }) {
  const { chips, cuisines, offers, order_again, to_rate } = home;
  return (
    <>
      <Suggestions home={home} />
      {chips.length > 0 && (
        <ul aria-label="Quick searches" className="flex flex-wrap gap-2">
          {chips.map(({ label, filters }) => (
            <li key={label}>
              <Link
                href={explorePath(filters)}
                className={cn(buttonVariants({ variant: "outline" }), "rounded-full px-4")}
              >
                {label}
              </Link>
            </li>
          ))}
        </ul>
      )}
      {cuisines.length > 0 && <CuisineRail cuisines={cuisines} />}
      {order_again.length > 0 && <OrdersAgain orders={order_again} />}
      {offers.length > 0 && <Offers places={offers} />}
      {to_rate && <RateLast order={to_rate} />}
    </>
  );
}

/** The usual, then what fits the time of day and the weather. Without its service there is none. */
function Suggestions({ home: { greeting, suggestion, usual, weather } }: { home: HomeView }) {
  if (!suggestion && !usual && !weather) return null;
  return (
    <div className="flex flex-col gap-3">
      {usual && <Idea hint="What you often order" idea={usual} />}
      {suggestion && <Idea hint={`${greeting} How about this?`} idea={suggestion} />}
      {weather && (
        <p className="-mt-2 flex flex-wrap items-center gap-x-3 px-1 text-sm text-muted-foreground">
          <span>{weather.text}</span>
          <a
            href={weather.source_url}
            target="_blank"
            rel="noreferrer"
            className="flex min-h-11 items-center underline underline-offset-4"
          >
            {weather.source}
            <span className="sr-only"> (opens a new tab)</span>
          </a>
        </p>
      )}
    </div>
  );
}

/** Tapping it sends its message to Genie. */
function Idea({ hint, idea }: { hint: string; idea: NonNullable<HomeView["usual"]> }) {
  const { send } = useChat();
  return (
    <button
      type="button"
      onClick={() => send({ message: idea.message })}
      className="flex min-h-18 items-center justify-between gap-4 rounded-xl border border-input bg-card px-4 py-3 text-left hover:bg-muted"
    >
      <span className="flex min-w-0 flex-col">
        <span className="text-sm text-muted-foreground">{hint}</span>
        <span className="text-lg font-semibold">{idea.label}</span>
      </span>
      <ArrowUpRight aria-hidden className="size-5 shrink-0 text-primary" />
    </button>
  );
}

function Offers({ places }: { places: HomeView["offers"] }) {
  return (
    <section aria-labelledby="offers" className="flex flex-col gap-3">
      <h2 id="offers" className="text-xl font-bold">
        Offers near you
      </h2>
      {/* One line that moves sideways on a phone, like the cuisines. */}
      <ul className="-mx-4 flex gap-3 overflow-x-auto px-4 py-1 sm:mx-0 sm:grid sm:grid-cols-2 sm:px-0">
        {places.map(({ id, name, cuisine, offer }) => (
          <li
            key={id}
            className="relative flex w-72 shrink-0 items-center gap-3 rounded-xl border bg-card p-3 hover:bg-muted has-focus-visible:outline-2 has-focus-visible:outline-offset-2 has-focus-visible:outline-primary sm:w-auto"
          >
            <CuisineDrawing name={cuisine} className="size-12" />
            <div className="min-w-0">
              <h3 className="font-sans font-semibold">
                <Link href={`/explore/${id}`} className="outline-none after:absolute after:inset-0">
                  {name}
                </Link>
              </h3>
              <OfferNote offer={offer} />
            </div>
          </li>
        ))}
      </ul>
    </section>
  );
}

/** Genie may still work when this part does not. */
function Fallback() {
  const { send } = useChat();
  return <Starters onChoose={(message) => send({ message })} />;
}

/** About as high as what follows, so the page does not jump. */
function Loading() {
  return (
    <div role="status" className="flex flex-col gap-7">
      <span className="sr-only">Loading ideas</span>
      {["h-18", "h-24", "h-28"].map((height) => (
        <div key={height} className={`animate-pulse rounded-xl bg-muted ${height}`} />
      ))}
    </div>
  );
}
