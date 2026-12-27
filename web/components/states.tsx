"use client";

import Link from "next/link";
import { useEffect, useState } from "react";

import { GenieAvatar } from "@/components/logo";
import { Button, buttonVariants } from "@/components/ui/button";

const SLOW_AFTER_MS = 3000;

export const WAKING_UP = "Waking the kitchen… This can take a minute.";

/** True after a few seconds. A sleeping server needs up to a minute, so then we say so. */
export function useIsSlow(afterMs = SLOW_AFTER_MS): boolean {
  const [isSlow, setIsSlow] = useState(false);
  useEffect(() => {
    const timer = setTimeout(() => setIsSlow(true), afterMs);
    return () => clearTimeout(timer);
  }, [afterMs]);
  return isSlow;
}

/** Three moving dots: somebody is busy with an answer. */
export function Dots() {
  return (
    <span aria-hidden className="inline-flex shrink-0 gap-1">
      {["", "[animation-delay:150ms]", "[animation-delay:300ms]"].map((delay) => (
        <span key={delay} className={`size-1.5 animate-dot rounded-full bg-primary ${delay}`} />
      ))}
    </span>
  );
}

/**
 * For live updates that have stopped. A phone that wakes up connects again within a moment, so
 * only a longer break is worth a word.
 */
export function Paused() {
  const isLong = useIsSlow();
  return (
    isLong && <p className="text-sm">Live updates are paused. They come back by themselves.</p>
  );
}

/** Grey shapes while something loads. */
export function Waiting() {
  const isSlow = useIsSlow();
  return (
    <div role="status" className="flex w-full flex-col gap-4">
      <span className={isSlow ? "" : "sr-only"}>{isSlow ? WAKING_UP : "Loading"}</span>
      {["w-1/2", "w-full", "w-4/5"].map((width) => (
        <div key={width} className={`h-11 animate-pulse rounded-md bg-muted ${width}`} />
      ))}
    </div>
  );
}

/** Genie, for a page that has nothing to show, and the way on. */
export function Nothing({ text, href, link }: { text: string; href: string; link: string }) {
  return (
    <div className="flex flex-col items-center gap-4 rounded-xl border border-dashed p-8 text-center">
      <GenieAvatar className="size-16" />
      <p>{text}</p>
      <Link href={href} className={buttonVariants()}>
        {link}
      </Link>
    </div>
  );
}

/** What happened, and one button that helps. */
export function Problem({ message, onRetry }: { message: string; onRetry: () => void }) {
  return (
    <div role="alert" className="flex flex-col items-start gap-4">
      <p>{message}</p>
      <Button onClick={onRetry}>Try again</Button>
    </div>
  );
}
