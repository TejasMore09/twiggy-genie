"use client";

import { useEffect } from "react";

/** Only visible around New Year, see lib/season.ts. */
export function NewYearBanner() {
  return (
    <div className="hidden items-center gap-4 rounded-xl bg-primary px-4 py-3 text-primary-foreground season:flex">
      <svg viewBox="0 0 48 48" aria-hidden className="size-10 shrink-0 stroke-current">
        <g fill="none" strokeWidth="2.5" strokeLinecap="round">
          <path d="M20 8v7M20 25v7M8 20h7M25 20h7M11.500 11.500l5 5M23.500 23.500l5 5M28.500 11.500l-5 5M16.500 23.500l-5 5" />
          <path d="M38 30v3M38 39v3M32 36h3M41 36h3" opacity="0.65" />
        </g>
      </svg>
      <div className="hidden season-before:block">
        <p className="font-heading text-lg font-bold">New Year is almost here</p>
        <p className="text-sm">Planning a party? Open a restaurant and choose “Order with friends”.</p>
      </div>
      <div className="hidden season-after:block">
        <p className="font-heading text-lg font-bold">Happy New Year!</p>
        <p className="text-sm">Start 2027 with something good to eat.</p>
      </div>
    </div>
  );
}

const COLOURS = ["bg-primary", "bg-primary/60", "bg-input", "bg-primary/30"];
const PIECES = Array.from({ length: 28 }, (_, index) => ({
  colour: COLOURS[index % COLOURS.length],
  // Spread out, and not in a pattern that the eye can see.
  left: `${(index * 37) % 100}%`,
  animationDelay: `${(index * 130) % 900}ms`,
  animationDuration: `${2200 + ((index * 170) % 1200)}ms`,
}));
const OVER_AFTER_MS = 4500;

/** Once per device. Someone who wants less motion sees none. */
export function Confetti() {
  useEffect(() => {
    const stop = () => delete document.documentElement.dataset.confetti;
    const timer = setTimeout(stop, OVER_AFTER_MS);
    return () => {
      clearTimeout(timer);
      stop();
    };
  }, []);
  return (
    <div
      aria-hidden
      data-testid="confetti"
      className="pointer-events-none fixed inset-0 z-30 hidden overflow-hidden confetti:block motion-reduce:hidden"
    >
      {PIECES.map(({ colour, ...style }) => (
        <span
          key={style.left}
          style={style}
          className={`absolute -top-4 h-3 w-2 animate-confetti rounded-[2px] ${colour}`}
        />
      ))}
    </div>
  );
}
