"use client";

import { Check, ChevronDown, CircleAlert, LoaderCircle } from "lucide-react";

import { last, stepsOf, type Step, type Turn } from "@/lib/chat";
import { count, ORDER_STATUS } from "@/lib/words";

const NAMES: Record<string, string> = {
  search_restaurants: "Search",
  get_menu: "Read the menu",
  view_cart: "Look at your cart",
  add_to_cart: "Change your cart",
  preview_order: "Prepare the order",
  place_order: "Place the order",
  track_order: "Check your order",
  cancel_order: "Cancel the order",
};

/**
 * What Genie did, one line per tool call. The lines are open while Genie works. Afterwards they
 * fold into one, so that the answer is what the eye finds.
 */
export function Steps({ turn }: { turn: Turn }) {
  const steps = stepsOf(turn);
  if (steps.length === 0) return null;
  if (turn.status === "answering") return <StepList steps={steps} />;
  const usage = last(turn, "turn.finished");
  const reason = last(turn, "decision")?.reason;
  const failed = steps.filter(({ result }) => result?.ok === false).length;
  return (
    <details className="group">
      <summary className="flex min-h-11 w-fit cursor-pointer list-none items-center gap-1.5 text-sm text-muted-foreground [&::-webkit-details-marker]:hidden">
        <ChevronDown
          aria-hidden
          className="size-4 -rotate-90 transition-transform group-open:rotate-0"
        />
        {count(steps.length, "step")}
        {failed > 0 && `, ${failed} without success`}
        {usage && ` in ${(usage.latency_ms / 1000).toFixed(1)} s`}
      </summary>
      <div className="flex flex-col gap-1 border-l-2 pl-3">
        <StepList steps={steps} />
        <div className="py-2 text-sm text-muted-foreground">
          {reason && <p>Why: {reason}</p>}
          {usage && (
            <p>
              {usage.model
                ? `${usage.model}, ${count(usage.llm_calls, "call")}, ${(usage.input_tokens + usage.output_tokens).toLocaleString("en-IN")} tokens, $${usage.cost_usd.toFixed(4)}`
                : "No language model was needed."}
            </p>
          )}
        </div>
      </div>
    </details>
  );
}

function StepList({ steps }: { steps: Step[] }) {
  return (
    <ol className="flex flex-col">
      {steps.map((step) => (
        <li key={step.call_id}>
          <details className="group/step">
            <summary className="flex min-h-11 cursor-pointer list-none items-center gap-2 text-sm [&::-webkit-details-marker]:hidden">
              <StepIcon step={step} />
              <span className="min-w-0 flex-1">{lineOf(step)}</span>
              <ChevronDown
                aria-hidden
                className="size-4 shrink-0 -rotate-90 text-muted-foreground transition-transform group-open/step:rotate-0"
              />
            </summary>
            <Details step={step} />
          </details>
        </li>
      ))}
    </ol>
  );
}

function StepIcon({ step: { result } }: { step: Step }) {
  if (!result) {
    return <LoaderCircle aria-hidden className="size-4 shrink-0 animate-spin text-primary" />;
  }
  return result.ok ? (
    <Check aria-hidden className="size-4 shrink-0 text-primary" />
  ) : (
    <CircleAlert aria-hidden className="size-4 shrink-0 text-primary" />
  );
}

function lineOf({ name, args, result }: Step): string {
  const what = typeof args.query === "string" ? ` for “${args.query}”` : "";
  const title = `${NAMES[name] ?? name}${what}`;
  if (!result) return title;
  const { summary } = result;
  return `${title}: ${(ORDER_STATUS as Record<string, string>)[summary] ?? summary}`;
}

function Details({ step: { name, args, result } }: { step: Step }) {
  const rows = Object.entries({
    tool: name,
    ...args,
    ...(result && { time: `${result.latency_ms} ms` }),
    ...(result?.error_code && { error: result.error_code }),
  });
  return (
    <dl className="mb-2 ml-6 grid grid-cols-[auto_1fr] gap-x-4 gap-y-0.5 text-sm text-muted-foreground">
      {rows.map(([key, value]) => (
        <div key={key} className="contents">
          <dt>{key.replaceAll("_", " ")}</dt>
          <dd className="wrap-anywhere">
            {typeof value === "string" ? value : JSON.stringify(value)}
          </dd>
        </div>
      ))}
    </dl>
  );
}
