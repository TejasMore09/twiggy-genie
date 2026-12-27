"use client";

import { Search, SlidersHorizontal, X } from "lucide-react";
import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { useId, useRef, useState } from "react";

import { BesideCart } from "@/components/cart";
import { CuisineDrawing, CuisineRail } from "@/components/cuisines";
import { PlaceFacts } from "@/components/dish";
import { Choice } from "@/components/form";
import { OfferNote } from "@/components/offer";
import { SignedInOnly } from "@/components/session";
import { Problem, Waiting } from "@/components/states";
import { Button } from "@/components/ui/button";
import { Input, Select } from "@/components/ui/input";
import { useLoaded } from "@/components/use-loaded";
import type { FoundRestaurant, HomeView, SearchResult } from "@/lib/api";
import {
  activeFilters,
  explorePath,
  filtersOf,
  LIMIT_NAMES,
  LIMITS,
  optionsOf,
  placesText,
  searchPath,
  SORTS,
  SWITCH_NAMES,
  SWITCHES,
  type Filters,
} from "@/lib/explore";
import { cn } from "@/lib/utils";
import { count, rupees, toYou } from "@/lib/words";

export function ExplorePage() {
  return (
    <SignedInOnly className="mx-auto w-full max-w-3xl px-4 py-10">
      {(account) => (
        <BesideCart>
          <div className="mx-auto flex w-full max-w-3xl min-w-0 flex-1 flex-col gap-6 px-4 py-10 sm:px-6">
            <div className="flex flex-col gap-1">
              <h1 className="text-3xl font-bold">Explore</h1>
              <p className="text-muted-foreground">
                Restaurants in {account.profile.city}, with dishes that fit your food rules
              </p>
            </div>
            <Explore />
          </div>
        </BesideCart>
      )}
    </SignedInOnly>
  );
}

function Explore() {
  const filters = filtersOf(useSearchParams());
  const { value: result, error, retry, isLoading } = useLoaded<SearchResult>(searchPath(filters));
  const { value: home } = useLoaded<HomeView>("/api/home");
  const active = activeFilters(filters);
  const results = useRef<HTMLHeadingElement>(null);
  // The address holds the filters, so a list can be shared and is still there after "back". This
  // does not ask the server for the page again, and two quick taps both count.
  const show = (next: Filters) => window.history.replaceState(null, "", explorePath(next));
  const change = (changes: Filters) =>
    show({ ...filtersOf(new URLSearchParams(window.location.search)), ...changes });
  const clear = () => {
    show({ sort: filters.sort });
    // The button that was pressed goes away.
    results.current?.focus();
  };
  return (
    <>
      <SearchField key={filters.query ?? ""} text={filters.query} onSearch={change} />
      {active.length === 0 && home && <CuisineRail cuisines={home.cuisines} />}
      <Controls filters={filters} onChange={change} />
      {active.length > 0 && (
        <ul aria-label="Filters in use" className="flex flex-wrap gap-2">
          {active.map(({ name, label }) => (
            <li key={name}>
              <Button
                variant="outline"
                aria-label={`Remove the filter ${label}`}
                className="rounded-full border-primary px-4 text-primary"
                onClick={() => {
                  change({ [name]: undefined });
                  results.current?.focus();
                }}
              >
                {label}
                <X aria-hidden />
              </Button>
            </li>
          ))}
        </ul>
      )}
      <section
        aria-labelledby="results"
        aria-busy={isLoading}
        className={cn("flex flex-col gap-4 transition-opacity", isLoading && result && "opacity-60")}
      >
        <h2 id="results" ref={results} tabIndex={-1} className="text-xl font-bold outline-none">
          {result && !error ? placesText(result.total_restaurants) : "Restaurants"}
        </h2>
        <p role="status" className="sr-only">
          {result && !isLoading && !error && `${placesText(result.total_restaurants)} found`}
        </p>
        {error ? (
          <Problem message={error.message} onRetry={retry} />
        ) : !result ? (
          <Waiting />
        ) : result.restaurants.length === 0 ? (
          <Nothing result={result} onClear={active.length > 0 ? clear : undefined} />
        ) : (
          <ul className="flex flex-col gap-3">
            {result.restaurants.map((restaurant) => (
              <Place key={restaurant.id} restaurant={restaurant} />
            ))}
          </ul>
        )}
      </section>
    </>
  );
}

function SearchField({
  text = "",
  onSearch,
}: {
  text?: string;
  onSearch: (changes: Filters) => void;
}) {
  return (
    <form
      role="search"
      method="post"
      className="flex gap-2"
      onSubmit={(event) => {
        event.preventDefault();
        const query = String(new FormData(event.currentTarget).get("query")).trim();
        onSearch({ query: query || undefined });
      }}
    >
      <Input
        type="search"
        name="query"
        aria-label="Search for a dish, a cuisine or a restaurant"
        placeholder="Dish, cuisine or restaurant"
        defaultValue={text}
        maxLength={100}
        autoComplete="off"
        enterKeyHint="search"
      />
      <Button type="submit" aria-label="Search" className="px-3">
        <Search aria-hidden />
      </Button>
    </form>
  );
}

function Controls({
  filters,
  onChange,
}: {
  filters: Filters;
  onChange: (changes: Filters) => void;
}) {
  const [isOpen, setIsOpen] = useState(false);
  const panelId = useId();
  return (
    <div className="flex flex-col gap-3">
      <div className="flex gap-2">
        <Button
          variant="outline"
          aria-expanded={isOpen}
          aria-controls={panelId}
          onClick={() => setIsOpen(!isOpen)}
        >
          <SlidersHorizontal aria-hidden />
          Filters
        </Button>
        <Select
          aria-label="Sort by"
          value={filters.sort ?? "relevance"}
          onChange={(event) => onChange({ sort: event.target.value as Filters["sort"] })}
          className="sm:w-52"
        >
          {Object.entries(SORTS).map(([sort, name]) => (
            <option key={sort} value={sort}>
              {name}
            </option>
          ))}
        </Select>
      </div>
      {isOpen && (
        <div
          id={panelId}
          className="grid grid-cols-1 gap-4 rounded-xl border bg-card p-4 min-[24rem]:grid-cols-2 sm:grid-cols-3"
        >
          {LIMIT_NAMES.map((name) => (
            <label key={name} className="flex flex-col gap-1 text-sm font-medium">
              {LIMITS[name].name}
              <Select
                value={filters[name] ?? ""}
                onChange={({ target }) =>
                  onChange({ [name]: target.value === "" ? undefined : Number(target.value) })
                }
              >
                <option value="">Any</option>
                {optionsOf(name, filters[name]).map((value) => (
                  <option key={value} value={value}>
                    {/* The name of the field says it already, and a phone has little room. */}
                    {LIMITS[name].label(value).replace("Rated ", "")}
                  </option>
                ))}
              </Select>
            </label>
          ))}
          <div className="flex flex-col justify-end gap-2">
            {SWITCH_NAMES.map((name) => (
              <Choice
                key={name}
                type="checkbox"
                label={SWITCHES[name]}
                checked={filters[name] ?? false}
                onChange={({ target }) => onChange({ [name]: target.checked || undefined })}
              />
            ))}
          </div>
        </div>
      )}
    </div>
  );
}

/** Why the list is empty, and a way out. */
function Nothing({ result, onClear }: { result: SearchResult; onClear?: () => void }) {
  const { blocked_matches: blocked, no_match_reason: reason } = result;
  return (
    <div className="flex flex-col items-start gap-4">
      {blocked ? (
        <div className="flex flex-col gap-2">
          <p>
            {count(blocked.count, "dish", "dishes")} would match, but not your food rules:{" "}
            {blocked.examples.join(", ")}.
          </p>
          <ul className="list-disc pl-5 text-sm text-muted-foreground">
            {blocked.reasons.map((text) => (
              <li key={text}>{toYou(text)}</li>
            ))}
          </ul>
        </div>
      ) : (
        <p>{toYou(reason ?? "Nothing was found.")}</p>
      )}
      {onClear && <Button onClick={onClear}>Clear all filters</Button>}
    </div>
  );
}

function Place({ restaurant }: { restaurant: FoundRestaurant }) {
  const { id, name, cuisine, is_open, rating, your_rating, distance_km, eta_minutes, offer } =
    restaurant;
  const { matching_dishes: dishes, matching_dish_count: dishCount } = restaurant;
  const more = dishCount - dishes.length;
  return (
    <li className="relative flex gap-4 rounded-xl border bg-card p-4 hover:bg-muted has-focus-visible:outline-2 has-focus-visible:outline-offset-2 has-focus-visible:outline-primary">
      <CuisineDrawing name={cuisine} className="hidden min-[24rem]:grid" />
      <div className="flex min-w-0 flex-1 flex-col gap-1">
        <h3 className="font-sans text-lg font-semibold">
          {/* The link covers the whole row, and a screen reader hears only the name. */}
          <Link href={`/explore/${id}`} className="outline-none after:absolute after:inset-0">
            {name}
          </Link>
        </h3>
        <p className="text-sm">
          {cuisine}
          {is_open ? `, from ${eta_minutes} min` : <strong>, closed now</strong>}
        </p>
        <PlaceFacts rating={rating} yours={your_rating} km={distance_km} />
        <OfferNote offer={offer} />
        <ul className="mt-1 flex flex-col text-sm">
          {dishes.map((dish) => (
            <li key={dish.id} className="flex justify-between gap-4">
              <span className="min-w-0">{dish.name}</span>
              <span className="tabular-nums">{rupees(dish.price)}</span>
            </li>
          ))}
          {more > 0 && (
            <li className="text-muted-foreground">and {count(more, "more dish", "more dishes")}</li>
          )}
        </ul>
      </div>
    </li>
  );
}
