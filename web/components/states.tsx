"use client";

import { useEffect, useState } from "react";

import { Button } from "@/components/ui/button";

const SLOW_AFTER_MS = 3000;

export const WAKING_UP = "Waking the kitchen up. This can take a minute.";

/** True after a few seconds. A sleeping server needs up to a minute, so then we say so. */
export function useIsSlow(): boolean {
  const [isSlow, setIsSlow] = useState(false);
  useEffect(() => {
    const timer = setTimeout(() => setIsSlow(true), SLOW_AFTER_MS);
    return () => clearTimeout(timer);
  }, []);
  return isSlow;
}

/** Grey shapes while something loads. */
export function Waiting() {
  const isSlow = useIsSlow();
  return (
    <div role="status" className="flex w-full flex-col gap-4">
      <span className={isSlow ? "" : "sr-only"}>
        {isSlow ? WAKING_UP : "Loading"}
      </span>
      {["w-1/2", "w-full", "w-4/5"].map((width) => (
        <div key={width} className={`h-11 animate-pulse rounded-md bg-muted ${width}`} />
      ))}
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
