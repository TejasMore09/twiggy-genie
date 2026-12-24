"use client";

import { Check, CircleAlert } from "lucide-react";
import { useCallback, useEffect, useId, useRef, useState } from "react";

import { Input } from "@/components/ui/input";
import { ApiError } from "@/lib/api";
import { cn } from "@/lib/utils";

/** What a control needs so that screen readers read out its hint and its error. */
type ControlProps = { id: string; "aria-describedby"?: string; "aria-invalid"?: true };

export function Field({
  label,
  hint,
  error,
  children,
}: {
  label: string;
  hint?: string;
  error?: React.ReactNode;
  children: (control: ControlProps) => React.ReactNode;
}) {
  const id = useId();
  const described = [hint && `${id}-hint`, error && `${id}-error`].filter(Boolean).join(" ");
  return (
    <div className="flex flex-col gap-1.5">
      <label htmlFor={id} className="font-medium">
        {label}
      </label>
      {hint && (
        <p id={`${id}-hint`} className="text-sm text-muted-foreground">
          {hint}
        </p>
      )}
      {children({
        id,
        ...(described && { "aria-describedby": described }),
        ...(error && { "aria-invalid": true }),
      })}
      {error && <ErrorText id={`${id}-error`}>{error}</ErrorText>}
    </div>
  );
}

/** Bold with an icon. Red is reserved for the non-veg mark. */
export function ErrorText({ className, children, ...props }: React.ComponentProps<"p">) {
  return (
    <p className={cn("flex gap-1.5 text-sm font-semibold", className)} {...props}>
      <CircleAlert aria-hidden className="mt-0.5 size-4 shrink-0 text-primary" />
      <span>{children}</span>
    </p>
  );
}

export function PasswordInput(props: React.ComponentProps<"input">) {
  const [isVisible, setIsVisible] = useState(false);
  return (
    <div className="relative">
      <Input
        {...props}
        name="password"
        type={isVisible ? "text" : "password"}
        maxLength={128}
        className="pr-18"
      />
      <button
        type="button"
        aria-label={isVisible ? "Hide password" : "Show password"}
        onClick={() => setIsVisible(!isVisible)}
        className="absolute inset-y-0 right-0 min-w-16 rounded-md px-3 text-sm font-medium text-primary -outline-offset-2"
      >
        {isVisible ? "Hide" : "Show"}
      </button>
    </div>
  );
}

/** A radio button or checkbox as a large tile. */
export function Choice({
  type,
  name,
  value,
  label,
  detail,
  ...props
}: { label: string; detail?: string } & React.ComponentProps<"input">) {
  return (
    <label className="flex min-h-11 cursor-pointer items-center gap-3 rounded-md border border-input bg-card px-3 py-2 has-checked:border-primary has-checked:bg-muted has-focus-visible:outline-2 has-focus-visible:outline-offset-2 has-focus-visible:outline-primary">
      {/* Drawn by us, because an iPhone fills an unselected one with dark grey in dark mode. */}
      <span className="relative grid size-5 shrink-0 place-items-center">
        <input
          type={type}
          name={name}
          value={value}
          className={cn(
            "peer col-start-1 row-start-1 size-5 appearance-none border-2 border-input bg-transparent outline-none checked:border-primary forced-colors:appearance-auto",
            type === "radio" ? "rounded-full checked:border-6" : "rounded-sm checked:bg-primary",
          )}
          {...props}
        />
        {type === "checkbox" && (
          <Check
            aria-hidden
            strokeWidth={3}
            className="pointer-events-none invisible col-start-1 row-start-1 size-4 text-primary-foreground peer-checked:visible forced-colors:hidden"
          />
        )}
      </span>
      <span className="flex flex-col">
        <span className="font-medium">{label}</span>
        {detail && <span className="text-sm text-muted-foreground">{detail}</span>}
      </span>
    </label>
  );
}

/** Sends a form: one request at a time, and a countdown after too many attempts. */
export function useSubmit(send: () => Promise<void>) {
  const [isBusy, setIsBusy] = useState(false);
  const [error, setError] = useState<ApiError | null>(null);
  const [secondsLeft, setSecondsLeft] = useState(0);
  const isSending = useRef(false);

  useEffect(() => {
    if (secondsLeft <= 0) return;
    const timer = setTimeout(() => setSecondsLeft(secondsLeft - 1), 1000);
    return () => clearTimeout(timer);
  }, [secondsLeft]);

  const submit = async () => {
    // State changes with the next render, and a double tap is faster than that.
    if (isSending.current) return;
    isSending.current = true;
    setIsBusy(true);
    setError(null);
    try {
      await send();
    } catch (problem) {
      if (!(problem instanceof ApiError)) throw problem;
      setError(problem);
      setSecondsLeft(problem.retryAfterSeconds);
    } finally {
      isSending.current = false;
      setIsBusy(false);
    }
  };

  const isWaiting = secondsLeft > 0;
  return { submit, error, isBusy, isWaiting, secondsLeft };
}

/** The error of the whole form. It is announced once, so the seconds are not read out. */
export function FormError({ error, secondsLeft }: { error: ApiError | null; secondsLeft: number }) {
  if (error?.code !== "RATE_LIMITED") {
    return <div role="alert">{error && <ErrorText>{error.message}</ErrorText>}</div>;
  }
  return (
    <>
      <div role="alert">
        <ErrorText>Too many attempts. Please wait a moment.</ErrorText>
      </div>
      <p className="text-sm">
        {secondsLeft > 0 ? `You can try again in ${secondsLeft} s.` : "You can try again now."}
      </p>
    </>
  );
}

/**
 * A `ref` for something that takes the place of the button that was pressed. Outside of the
 * components on purpose: the same function means that React calls it only when the element appears.
 */
export function focusWhenShown(element: HTMLElement | null): void {
  element?.focus();
}

/** Moves the focus to the first wrong field, every time `problems` changes. */
export function useFocusOnProblem(problems: object) {
  const form = useRef<HTMLFormElement>(null);
  const focusFirst = useCallback(() => {
    form.current?.querySelector<HTMLElement>("[aria-invalid=true], [data-invalid]")?.focus();
  }, []);
  useEffect(focusFirst, [problems, focusFirst]);
  return form;
}
