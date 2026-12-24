import { useEffect, useState } from "react";

import { serverNow } from "./clock.ts";

/** The time of the server, once per second. After `end` it stands still. */
export function useNow(end: string | undefined): number {
  const [now, setNow] = useState(serverNow);
  const last = end ? Date.parse(end) : 0;
  const isOver = now >= last;
  useEffect(() => {
    if (isOver) return;
    const timer = setInterval(() => setNow(serverNow()), 1000);
    return () => clearInterval(timer);
  }, [isOver]);
  return now;
}
