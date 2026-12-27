import Link from "next/link";

import { cn } from "@/lib/utils";

/**
 * Our own mark: a T that is a twig with two leaves, and the spark of Genie. The files for other
 * places are in public/brand.
 */
export function Logo() {
  return (
    <Link href="/" className="inline-flex min-h-11 items-center gap-1.5 rounded-md">
      <svg viewBox="0 0 32 32" aria-hidden className="size-9 text-primary">
        <path
          d="M15.2 29.2C16.4 24 16 18 16 13.6"
          fill="none"
          stroke="currentColor"
          strokeWidth="2.6"
          strokeLinecap="round"
        />
        <path d="M16.2 14.6C14.9 6.6 8.7 3.6 2.2 5c.9 6.9 6.6 10.7 14 9.6Z" fill="currentColor" />
        <path
          d="M16.2 14.6c1.3-8 7.5-11 13.6-9.6-.9 6.9-6.2 10.7-13.6 9.6Z"
          fill="currentColor"
          opacity="0.62"
        />
        <path
          d="M23.8 17.4c.55 3.25 1.75 4.45 5 5-3.25.55-4.45 1.75-5 5-.55-3.25-1.75-4.45-5-5 3.25-.55 4.45-1.75 5-5Z"
          fill="currentColor"
        />
      </svg>
      <span className="font-heading text-2xl font-bold tracking-tight">Twiggy</span>
    </Link>
  );
}

/** Genie's face in a circle. Its name is always next to it or clear from the page. */
export function GenieAvatar({ className }: { className?: string }) {
  return (
    <span
      aria-hidden
      className={cn(
        "grid size-8 shrink-0 place-items-center rounded-full bg-primary text-primary-foreground",
        className,
      )}
    >
      <svg viewBox="4 1 24 29" className="h-[72%]">
        <path d="M16 8.3C15.3 4.7 12.4 2.7 8.9 3c.4 3.4 3.2 5.7 7.1 5.3Z" fill="currentColor" />
        <path
          d="M16 8.3c.7-3.6 3.6-5.6 7.1-5.3-.4 3.4-3.2 5.7-7.1 5.3Z"
          fill="currentColor"
          opacity="0.62"
        />
        <path
          d="M16 8.2c5.4 0 9.3 3.7 9.3 8.7 0 4.5-3 7.2-6.5 8.3-1.4.45-1.3 2.2.7 3.7C15.6 29.2 12.4 26.9 10.1 24.8 7.9 22.8 6.7 20.3 6.7 16.9c0-5 3.9-8.7 9.3-8.7Z"
          fill="currentColor"
        />
        <g className="fill-primary stroke-primary">
          <ellipse cx="12.7" cy="16.2" rx="1.35" ry="1.9" stroke="none" />
          <ellipse cx="19.3" cy="16.2" rx="1.35" ry="1.9" stroke="none" />
          <path
            d="M13.4 20.3c1.5 1.5 3.7 1.5 5.2 0"
            fill="none"
            strokeWidth="1.3"
            strokeLinecap="round"
          />
        </g>
      </svg>
    </span>
  );
}
