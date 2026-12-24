"use client";

import { useRef, useState } from "react";

import { AskFirst } from "@/components/ask-first";
import { CopyButton } from "@/components/copy-button";
import { Field, focusWhenShown, FormError, useFocusOnProblem } from "@/components/form";
import { Problem, Waiting } from "@/components/states";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { useLoaded } from "@/components/use-loaded";
import { useSave } from "@/components/use-save";
import { request, type AccessKey, type NewAccessKey } from "@/lib/api";
import type { Problems } from "@/lib/profile-form";
import { dayAndTimeOf, dayOf } from "@/lib/words";

/** The keys of the user. `onCreated` gets a new one, because it is only ever shown once. */
export function AccessKeys({
  fresh,
  onCreated,
}: {
  fresh: NewAccessKey | null;
  onCreated: (key: NewAccessKey | null) => void;
}) {
  const { value: keys, setValue, error, retry } = useLoaded<AccessKey[]>("/api/tokens");
  const [problems, setProblems] = useState<Problems>({});
  const [news, setNews] = useState("");
  const box = useRef<HTMLElement>(null);
  const form = useFocusOnProblem(problems);
  const { submit, error: notCreated, isBusy, secondsLeft } = useSave(async () => {
    const name = String(new FormData(form.current!).get("label") ?? "").trim();
    setProblems(name ? {} : { label: "Give it a name, such as Claude." });
    if (!name) return;
    const created = await request<NewAccessKey>("POST", "/api/tokens", { name });
    form.current?.reset();
    onCreated(created);
    setNews("");
    setValue([created, ...(keys ?? [])]);
  });
  const revoke = async ({ id, name }: AccessKey) => {
    await request("DELETE", `/api/tokens/${id}`);
    if (fresh?.id === id) onCreated(null);
    setValue(keys!.filter((key) => key.id !== id));
    setNews(`${name} can no longer use your account.`);
    box.current?.focus();
  };
  return (
    <Card ref={box} tabIndex={-1} title="Access keys" className="gap-5 outline-none">
      <h2 className="text-xl font-bold">1. Create an access key</h2>
      <p>
        An assistant with your key can search, fill your cart, and order after your yes. It cannot
        change your food rules, your addresses or your account.
      </p>
      <form
        ref={form}
        noValidate
        onSubmit={(event) => {
          event.preventDefault();
          void submit();
        }}
        className="flex flex-col gap-3"
      >
        <Field label="Which assistant is it for?" error={problems.label}>
          {(control) => <Input {...control} name="label" maxLength={60} placeholder="Claude" />}
        </Field>
        <FormError error={notCreated} secondsLeft={secondsLeft} />
        <Button type="submit" disabled={isBusy} focusableWhenDisabled className="self-start">
          {isBusy ? "Creating…" : "Create a key"}
        </Button>
      </form>
      {fresh && (
        <div
          role="group"
          aria-label="Your new key"
          key={fresh.id}
          ref={focusWhenShown}
          tabIndex={-1}
          className="flex flex-col gap-3 rounded-md border-2 border-primary p-4 outline-none"
        >
          <p className="font-semibold">Copy your key now. You will not see it again.</p>
          <code className="rounded-md bg-muted p-3 text-sm wrap-anywhere select-all">
            {fresh.token}
          </code>
          <CopyButton text={fresh.token} label="Copy the key" />
        </div>
      )}
      <p role="status" className="empty:hidden">
        {news}
      </p>
      {error && <Problem message={error.message} onRetry={retry} />}
      {!error && !keys && <Waiting />}
      {keys && keys.length > 0 && (
        <div className="flex flex-col gap-2">
          <h3 className="font-sans font-semibold">Your keys</h3>
          <ul className="flex flex-col divide-y border-y">
            {keys.map((key) => (
              <li key={key.id} className="flex flex-wrap items-center justify-between gap-2 py-3">
                <div className="min-w-0 flex-1 basis-48">
                  <p className="font-medium wrap-anywhere">{key.name}</p>
                  <p className="text-sm text-muted-foreground">
                    {key.prefix}… ·{" "}
                    {key.last_used_at
                      ? `used ${dayAndTimeOf(key.last_used_at)}`
                      : "not used yet"}{" "}
                    · works until {dayOf(key.expires_at)}
                  </p>
                </div>
                <AskFirst
                  label="Remove"
                  of={key.name}
                  question={`Remove ${key.name}? It stops working at once.`}
                  yes="Yes, remove it"
                  no="Keep it"
                  onYes={() => revoke(key)}
                />
              </li>
            ))}
          </ul>
        </div>
      )}
    </Card>
  );
}
