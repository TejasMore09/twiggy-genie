"use client";

import { useEffect, useState } from "react";

import { Button } from "@/components/ui/button";

const SLOW_AFTER_MS = 3000;

/** Grey shapes while something loads. A sleeping server needs up to a minute, so say so. */
export function Waiting() {
  const [isSlow, setIsSlow] = useState(false);
  useEffect(() => {
    const timer = setTimeout(() => setIsSlow(true), SLOW_AFTER_MS);
    return () => clearTimeout(timer);
  }, []);
  return (
    <div role="status" className="flex w-full flex-col gap-4">
      <span className={isSlow ? "" : "sr-only"}>
        {isSlow ? "Waking the kitchen up. This can take a minute." : "Loading"}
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
