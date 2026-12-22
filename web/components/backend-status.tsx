"use client";

import { useEffect, useState } from "react";

type Status = "checking" | "ready" | "unreachable";

const LABELS: Record<Status, string> = {
  checking: "Connecting to the kitchen. This can take a minute after a quiet spell.",
  ready: "API is up",
  unreachable: "API is not reachable. Reload to try again.",
};

const DOTS: Record<Status, string> = {
  checking: "bg-amber-500 motion-safe:animate-pulse",
  ready: "bg-emerald-600",
  unreachable: "bg-red-600",
};

export function BackendStatus() {
  const [status, setStatus] = useState<Status>("checking");

  useEffect(() => {
    const controller = new AbortController();
    fetch("/healthz", { signal: controller.signal, cache: "no-store" })
      .then((response) => setStatus(response.ok ? "ready" : "unreachable"))
      .catch(() => {
        if (!controller.signal.aborted) setStatus("unreachable");
      });
    return () => controller.abort();
  }, []);

  return (
    <p role="status" className="flex items-center gap-2 text-sm">
      <span aria-hidden className={`size-2.5 shrink-0 rounded-full ${DOTS[status]}`} />
      {LABELS[status]}
    </p>
  );
}
