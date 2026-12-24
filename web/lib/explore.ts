import type { FilterValues, Sort } from "./api.ts";
import { count, SPICE } from "./words.ts";

export const SORTS: Record<Sort, string> = {
  relevance: "Best match",
  rating: "Highest rated",
  eta: "Fastest",
  distance: "Nearest",
  price: "Cheapest dish",
};

type Limit = {
  name: string;
  options: number[];
  /** What the API accepts. */
  range: [number, number];
  isWhole: boolean;
  label: (value: number) => string;
};

/** The filters with a number. The keys are the names that the API uses. */
export const LIMITS = {
  max_price: {
    name: "Price of a dish",
    options: [150, 200, 299, 400],
    range: [1, 100_000],
    isWhole: true,
    label: (value) => `Up to ₹${value}`,
  },
  max_eta_minutes: {
    name: "Delivery time",
    options: [25, 35, 45],
    range: [1, 600],
    isWhole: true,
    label: (value) => `Up to ${value} min`,
  },
  min_rating: {
    name: "Rating",
    options: [3.5, 4, 4.5],
    range: [0, 5],
    isWhole: false,
    label: (value) => `Rated ${value.toFixed(1)} or higher`,
  },
  max_distance_km: {
    name: "Distance",
    options: [3, 5, 8],
    range: [0.1, 100],
    isWhole: false,
    label: (value) => `Up to ${value} km`,
  },
  max_spice: {
    name: "Spice",
    options: [0, 1, 2, 3],
    range: [0, 5],
    isWhole: true,
    label: (value) => (value === 0 ? SPICE[0]! : `Up to ${SPICE[value]!.toLowerCase()}`),
  },
} satisfies Record<string, Limit>;
export type LimitName = keyof typeof LIMITS;
export const LIMIT_NAMES = Object.keys(LIMITS) as LimitName[];

export const SWITCHES = { veg_only: "Veg dishes", jain_only: "Jain", has_offer: "With an offer" };
export type SwitchName = keyof typeof SWITCHES;
export const SWITCH_NAMES = Object.keys(SWITCHES) as SwitchName[];

export type Filters = { query?: string; cuisine?: string; sort?: Sort } & {
  [name in LimitName]?: number;
} & { [name in SwitchName]?: true };

const LONGEST_TEXT = { query: 100, cuisine: 60 };

/** The filters live in the address of the page. Anything in it that makes no sense is left out. */
export function filtersOf(params: URLSearchParams): Filters {
  const filters: Filters = {};
  for (const name of ["query", "cuisine"] as const) {
    const text = params.get(name)?.trim().slice(0, LONGEST_TEXT[name]);
    if (text) filters[name] = text;
  }
  for (const name of LIMIT_NAMES) {
    const { range, isWhole }: Limit = LIMITS[name];
    const value = Number(params.get(name) || NaN);
    const isGood = value >= range[0] && value <= range[1] && (!isWhole || Number.isInteger(value));
    if (isGood) filters[name] = value;
  }
  for (const name of SWITCH_NAMES) {
    if (params.get(name) === "true") filters[name] = true;
  }
  const sort = params.get("sort");
  if (sort && Object.hasOwn(SORTS, sort)) filters.sort = sort as Sort;
  return filters;
}

/** The page with these filters. The usual order and empty values are not written down. */
export function explorePath(filters: Filters | FilterValues): string {
  const params = new URLSearchParams();
  for (const [name, value] of Object.entries(filters)) {
    if (value !== undefined && value !== "relevance") params.set(name, String(value));
  }
  return params.size > 0 ? `/explore?${params}` : "/explore";
}

/** Closed restaurants are wanted too. The API puts them last. */
export function searchPath(filters: Filters): string {
  return `/api/restaurants${explorePath({ ...filters, include_closed: true }).replace("/explore", "")}`;
}

/** What narrows the list, as chips that can be taken away. The order of the list does not. */
export function activeFilters(filters: Filters): { name: keyof Filters; label: string }[] {
  const active: { name: keyof Filters; label: string }[] = [];
  if (filters.query) active.push({ name: "query", label: `“${filters.query}”` });
  if (filters.cuisine) active.push({ name: "cuisine", label: filters.cuisine });
  for (const name of SWITCH_NAMES) {
    if (filters[name]) active.push({ name, label: SWITCHES[name] });
  }
  for (const name of LIMIT_NAMES) {
    const value = filters[name];
    if (value !== undefined) active.push({ name, label: LIMITS[name].label(value) });
  }
  return active;
}

/** The choices of a menu, and the value from the address if it is another one. */
export function optionsOf(name: LimitName, value: number | undefined): number[] {
  const { options }: Limit = LIMITS[name];
  if (value === undefined || options.includes(value)) return options;
  return [...options, value].sort((a, b) => a - b);
}

export function placesText(places: number): string {
  return places === 0 ? "No restaurants" : count(places, "restaurant");
}
