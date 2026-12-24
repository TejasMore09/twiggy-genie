"use client";

import { ArrowUpRight } from "lucide-react";
import Link from "next/link";

import { useChat } from "@/components/chat-state";
import { CuisineRail } from "@/components/cuisines";
import { NewYearBanner } from "@/components/new-year";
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
      <div className="flex flex-col gap-2">
        <h1 className="text-4xl font-bold tracking-tight wrap-anywhere">Hello, {name}</h1>
        <p className="text-lg text-muted-foreground">What do you feel like eating?</p>
      </div>
      {home ? <Ideas home={home} /> : error ? <Fallback /> : <Loading />}
    </div>
  );
}

function Ideas({ home: { greeting, suggestion, chips, cuisines } }: { home: HomeView }) {
  const { send } = useChat();
  return (
    <>
      {suggestion && (
        <button
          type="button"
          onClick={() => send({ message: suggestion.message })}
          className="flex min-h-18 items-center justify-between gap-4 rounded-xl border border-input bg-card px-4 py-3 text-left hover:bg-muted"
        >
          <span className="flex flex-col">
            <span className="text-sm text-muted-foreground">{greeting} How about this?</span>
            <span className="text-lg font-semibold">{suggestion.label}</span>
          </span>
          <ArrowUpRight aria-hidden className="size-5 shrink-0 text-primary" />
        </button>
      )}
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
    </>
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
