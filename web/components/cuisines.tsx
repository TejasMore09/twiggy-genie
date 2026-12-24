import Link from "next/link";

import type { Cuisine } from "@/lib/api";
import { explorePath } from "@/lib/explore";
import { cn } from "@/lib/utils";
import { count } from "@/lib/words";

const BOWL = <path d="M7 23h34c0 8-5 14-11 16v2H18v-2C12 37 7 31 7 23Z" />;

/** Our own drawings, in the colour of the text. The dataset has no pictures. */
const DRAWINGS: Record<string, React.ReactNode> = {
  Biryani: (
    <>
      <path d="M10 24h28l-3 12a4 4 0 0 1-4 3H17a4 4 0 0 1-4-3Z" />
      <rect x="7" y="19" width="34" height="5" rx="2.5" opacity="0.65" />
      <path d="M13 18c1-6 6-9 11-9s10 3 11 9Z" opacity="0.35" />
    </>
  ),
  Chinese: (
    <>
      {BOWL}
      <path d="M12 21c2-5 7-7 12-7s10 2 12 7Z" opacity="0.35" />
      <path d="M22 13 35 4M30 14 42 7" className="stroke-current" strokeWidth="2.5" />
    </>
  ),
  Desserts: (
    <>
      <circle cx="24" cy="16" r="9" opacity="0.35" />
      <circle cx="24" cy="6" r="2.5" />
      <path d="M10 20h28l-6 13H16Z" />
      <path d="M24 33v7M17 41h14" className="stroke-current" strokeWidth="2.500" />
    </>
  ),
  Healthy: (
    <>
      <path d="M7 25h34a17 15 0 0 1-34 0Z" />
      <path d="M13 23C11 15 16 9 23 8c1 7-3 14-10 15Z" opacity="0.65" />
      <path d="M24 23c1-7 6-11 13-11 0 7-5 11-13 11Z" opacity="0.35" />
    </>
  ),
  "North Indian": (
    <>
      <path d="M9 23h30a15 15 0 0 1-30 0Z" />
      <path d="M15 21c0-8 4-13 9-13s9 5 9 13Z" opacity="0.35" />
      <path
        d="M9 27H6a3 3 0 0 1 0-5h2M39 27h3a3 3 0 0 0 0-5h-2"
        fill="none"
        className="stroke-current"
        strokeWidth="2.5"
      />
    </>
  ),
  Seafood: (
    <>
      <path d="M5 24c6-10 19-12 28-2l9-7v18l-9-7C24 36 11 34 5 24Z" />
      <circle cx="14" cy="22" r="2" className="fill-muted" />
    </>
  ),
  "South Indian": (
    <>
      <ellipse cx="24" cy="34" rx="20" ry="6" opacity="0.35" />
      <ellipse cx="24" cy="19" rx="9" ry="6" opacity="0.65" />
      <ellipse cx="15" cy="29" rx="9" ry="6" />
      <ellipse cx="33" cy="29" rx="9" ry="6" />
    </>
  ),
  "Street Food": (
    <>
      <path d="M8 22a16 13 0 0 1 32 0Z" />
      <rect x="6" y="24" width="36" height="6" rx="3" opacity="0.35" />
      <path d="M8 32h32v2a5 5 0 0 1-5 5H13a5 5 0 0 1-5-5Z" opacity="0.65" />
    </>
  ),
  Dosa: (
    <>
      <path d="M5 29 36 9a6 6 0 0 1 6 9L12 37a5 5 0 0 1-7-8Z" />
      <circle cx="35" cy="34" r="8" opacity="0.35" />
      <circle cx="35" cy="34" r="4" opacity="0.65" />
    </>
  ),
  Thali: (
    <>
      <circle cx="24" cy="24" r="20" opacity="0.35" />
      <circle cx="16" cy="17" r="5" />
      <circle cx="31" cy="16" r="5" />
      <circle cx="34" cy="29" r="4" />
      <circle cx="19" cy="31" r="7" opacity="0.65" />
    </>
  ),
  Noodles: (
    <>
      {BOWL}
      <path
        d="M16 21V9M22 21V9M28 21V9M9 7l30-2"
        fill="none"
        className="stroke-current"
        strokeWidth="2.5"
      />
    </>
  ),
};

export function CuisineDrawing({ name, className }: { name: string; className?: string }) {
  return (
    <span
      aria-hidden
      className={cn(
        "grid size-16 shrink-0 place-items-center rounded-full bg-muted text-primary",
        className,
      )}
    >
      <svg viewBox="0 0 48 48" strokeLinecap="round" className="size-3/5 fill-current">
        {DRAWINGS[name] ?? DRAWINGS.Thali}
      </svg>
    </span>
  );
}

/** One line that moves sideways on a phone, and several lines where there is room. */
export function CuisineRail({ cuisines }: { cuisines: Cuisine[] }) {
  return (
    <ul
      aria-label="Cuisines"
      className="-mx-4 flex gap-2 overflow-x-auto px-4 py-1 sm:mx-0 sm:flex-wrap sm:px-0"
    >
      {cuisines.map(({ label, filters, restaurant_count }) => (
        <li key={label} className="shrink-0">
          <Link
            href={explorePath(filters)}
            className="flex w-23 flex-col items-center gap-1 rounded-lg p-1 text-center text-sm font-medium hover:text-primary"
          >
            <CuisineDrawing name={label} />
            {label}
            <span className="text-xs font-normal text-muted-foreground">
              {count(restaurant_count, "place")}
            </span>
          </Link>
        </li>
      ))}
    </ul>
  );
}
