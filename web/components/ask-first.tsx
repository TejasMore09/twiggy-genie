"use client";

import { useState } from "react";

import { focusWhenShown, FormError } from "@/components/form";
import { Button } from "@/components/ui/button";
import { useSave } from "@/components/use-save";

/** A button for something that cannot be undone. It asks in its own place before it acts. */
export function AskFirst({
  label,
  of,
  question,
  yes,
  no,
  onYes,
}: {
  label: string;
  /** What the button is about. Only screen readers need it, because it is not beside the name. */
  of: string;
  question: string;
  yes: string;
  no: string;
  onYes: () => Promise<void>;
}) {
  const [step, setStep] = useState<"start" | "asking" | "kept">("start");
  const { submit, error, isBusy, secondsLeft } = useSave(onYes);
  if (step !== "asking") {
    return (
      <Button
        ref={step === "kept" ? focusWhenShown : undefined}
        variant="ghost"
        className="px-3"
        aria-label={`${label} ${of}`}
        onClick={() => setStep("asking")}
      >
        {label}
      </Button>
    );
  }
  return (
    <div
      role="group"
      aria-label={question}
      ref={focusWhenShown}
      tabIndex={-1}
      className="flex basis-full flex-col items-start gap-3 rounded-md border p-3 outline-none"
    >
      <p>{question}</p>
      <FormError error={error} secondsLeft={secondsLeft} />
      <div className="flex flex-wrap gap-2">
        <Button disabled={isBusy} focusableWhenDisabled onClick={() => void submit()}>
          {yes}
        </Button>
        <Button variant="outline" disabled={isBusy} onClick={() => setStep("kept")}>
          {no}
        </Button>
      </div>
    </div>
  );
}
