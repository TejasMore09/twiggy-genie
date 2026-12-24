"use client";

import { ArrowUpRight } from "lucide-react";

const STARTERS = [
  "Something light under ₹300",
  "A filling dinner in 30 minutes",
  "Something spicy, please",
];

/** A few first messages for someone who does not know what to write. */
export function Starters({
  onChoose,
  disabled,
}: {
  onChoose: (message: string) => void;
  disabled?: boolean;
}) {
  return (
    <ul className="flex flex-col divide-y border-y">
      {STARTERS.map((message) => (
        <li key={message}>
          <button
            type="button"
            disabled={disabled}
            onClick={() => onChoose(message)}
            className="flex min-h-14 w-full items-center justify-between gap-4 text-left font-medium hover:text-primary disabled:opacity-60"
          >
            {message}
            <ArrowUpRight aria-hidden className="size-5 shrink-0 text-primary" />
          </button>
        </li>
      ))}
    </ul>
  );
}
