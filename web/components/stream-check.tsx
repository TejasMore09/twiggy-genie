"use client";

import { useState } from "react";

import { readSse } from "@/lib/sse";

type Run = {
  expected: number;
  /** Seconds after the first event at which each event arrived. */
  arrivals: number[];
  state: "running" | "finished" | "cut" | "failed";
};

/** Temporary: shows whether the hosting setup streams or buffers. */
export function StreamCheck() {
  const [run, setRun] = useState<Run | null>(null);
  const running = run?.state === "running";

  async function start(ticks: number) {
    const arrivals: number[] = [];
    const show = (state: Run["state"]) =>
      setRun({ expected: ticks, arrivals: [...arrivals], state });
    show("running");
    try {
      const response = await fetch(`/api/spike/stream?ticks=${ticks}`, { method: "POST" });
      if (!response.ok || !response.body) return show("failed");
      let first = 0;
      for await (const event of readSse(response.body)) {
        if (event.event !== "tick") continue;
        const now = performance.now();
        first ||= now;
        arrivals.push((now - first) / 1000);
        show("running");
      }
      show(arrivals.length === ticks ? "finished" : "cut");
    } catch {
      show(arrivals.length > 0 ? "cut" : "failed");
    }
  }

  return (
    <section className="flex flex-col gap-3">
      <h2 className="font-semibold">Streaming check</h2>
      <div className="flex gap-3">
        {[8, 150].map((ticks) => (
          <button
            key={ticks}
            type="button"
            disabled={running}
            onClick={() => start(ticks)}
            className="min-h-11 cursor-pointer rounded-lg border border-current px-4 text-sm disabled:cursor-not-allowed disabled:opacity-50"
          >
            Run {ticks} s
          </button>
        ))}
      </div>
      {run && (
        <p role="status" className="text-sm tabular-nums" data-testid="stream-result">
          {describe(run)}
        </p>
      )}
    </section>
  );
}

function describe({ expected, arrivals, state }: Run): string {
  const seconds = (arrivals.at(-1) ?? 0).toFixed(1);
  const progress = `${arrivals.length} of ${expected} events over ${seconds} s`;
  switch (state) {
    case "running":
      return `Running: ${progress}`;
    case "failed":
      return "Failed: the API did not answer.";
    case "cut":
      return `Cut off: ${progress}`;
    case "finished":
      // One event is sent per second, so a true stream takes about expected - 1 seconds.
      return (arrivals.at(-1) ?? 0) >= (expected - 1) * 0.8
        ? `Streaming works: ${progress}`
        : `Buffered: ${progress}`;
  }
}
