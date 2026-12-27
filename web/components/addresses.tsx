"use client";

import { Plus } from "lucide-react";
import { useRef, useState } from "react";

import { AskFirst } from "@/components/ask-first";
import { useCart } from "@/components/cart-state";
import { Field, focusWhenShown, FormError, useFocusOnProblem } from "@/components/form";
import { PlaceFields, WithOptions } from "@/components/profile-fields";
import { useSession } from "@/components/session";
import { Problem, Waiting } from "@/components/states";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { useLoaded } from "@/components/use-loaded";
import { useSave } from "@/components/use-save";
import { request, type Address } from "@/lib/api";
import { readAddress, type Problems } from "@/lib/profile-form";

export function Addresses() {
  const { session, refresh } = useSession();
  // Everybody uses the same demo accounts, and the server refuses to change them.
  const isDemo = session.status === "signed-in" && session.account.is_demo;
  const { refresh: refreshCart } = useCart();
  const { value: addresses, setValue, error, retry } = useLoaded<Address[]>("/api/addresses");
  // The id of the address that is being changed, or "new".
  const [editing, setEditing] = useState<string | null>(null);
  const [news, setNews] = useState("");
  const box = useRef<HTMLElement>(null);

  const open = (id: string) => {
    setNews("");
    setEditing(id);
  };
  const close = (news = "") => {
    setEditing(null);
    setNews(news);
    box.current?.focus();
  };
  /** Other pages and the cart depend on where food goes. */
  const moved = () => Promise.all([refresh(), refreshCart()]);

  const save = async (saved: Address) => {
    const isNew = !addresses!.some(({ id }) => id === saved.id);
    setValue(
      isNew
        ? [...addresses!, saved]
        : addresses!.map((address) => (address.id === saved.id ? saved : address)),
    );
    if (saved.is_default) await moved();
    close(isNew ? `${saved.label} is added. Food still goes where it went before.` : "Saved.");
  };
  const use = async ({ id, label }: Address) => {
    await request("POST", `/api/addresses/${id}/use`);
    setValue(addresses!.map((address) => ({ ...address, is_default: address.id === id })));
    await moved();
    close(`Food now goes to ${label}.`);
  };
  const remove = async ({ id, label }: Address) => {
    await request("DELETE", `/api/addresses/${id}`);
    setValue(addresses!.filter((address) => address.id !== id));
    close(`${label} is deleted.`);
  };

  return (
    <Card ref={box} tabIndex={-1} title="Addresses" className="gap-4 outline-none">
      <h2 className="text-xl font-bold">Addresses</h2>
      <p role="status" className="empty:hidden">
        {news}
      </p>
      {error && <Problem message={error.message} onRetry={retry} />}
      {!error && !addresses && <Waiting />}
      {addresses && (
        <>
          <ul className="flex flex-col divide-y border-y">
            {addresses.map((address) => (
              <li key={address.id} className="py-4">
                {editing === address.id ? (
                  <AddressForm saved={address} onClose={() => close()} onSaved={save} />
                ) : (
                  <Entry
                    address={address}
                    isFixed={isDemo}
                    onUse={() => use(address)}
                    onEdit={() => open(address.id)}
                    onDelete={() => remove(address)}
                  />
                )}
              </li>
            ))}
          </ul>
          {editing === "new" && <AddressForm onClose={() => close()} onSaved={save} />}
          {editing !== "new" && !isDemo && (
            <Button variant="outline" className="self-start" onClick={() => open("new")}>
              <Plus aria-hidden />
              Add an address
            </Button>
          )}
        </>
      )}
    </Card>
  );
}

function Entry({
  address,
  isFixed,
  onUse,
  onEdit,
  onDelete,
}: {
  address: Address;
  isFixed: boolean;
  onUse: () => Promise<void>;
  onEdit: () => void;
  onDelete: () => Promise<void>;
}) {
  const { label, address_line, locality, city, is_default } = address;
  const { submit, error, isBusy, secondsLeft } = useSave(onUse);
  return (
    <div className="flex flex-col gap-2">
      <h3 className="flex flex-wrap items-center gap-x-3 font-sans font-semibold wrap-anywhere">
        {label}
        {is_default && <span className="text-sm text-primary">Food goes here</span>}
      </h3>
      <p className="wrap-anywhere">
        {address_line}, {locality}, {city}
      </p>
      <FormError error={error} secondsLeft={secondsLeft} />
      {!isFixed && (
        <div className="flex flex-wrap gap-2">
          {!is_default && (
            <Button
              variant="outline"
              disabled={isBusy}
              focusableWhenDisabled
              aria-label={`Deliver here: ${label}`}
              onClick={() => void submit()}
            >
              Deliver here
            </Button>
          )}
          <Button
            variant={is_default ? "outline" : "ghost"}
            className={is_default ? undefined : "px-3"}
            aria-label={`Edit ${label}`}
            onClick={onEdit}
          >
            Edit
          </Button>
          {!is_default && (
            <AskFirst
              label="Delete"
              of={label}
              question={`Delete ${label}?`}
              yes="Yes, delete it"
              no="Keep it"
              onYes={onDelete}
            />
          )}
        </div>
      )}
    </div>
  );
}

export function AddressForm({
  saved,
  onClose,
  onSaved,
}: {
  saved?: Address;
  onClose: () => void;
  onSaved: (address: Address) => Promise<void>;
}) {
  const [problems, setProblems] = useState<Problems>({});
  const form = useFocusOnProblem(problems);
  const { submit, error, isBusy, secondsLeft } = useSave(async () => {
    const { input, problems } = readAddress(new FormData(form.current!));
    setProblems(problems);
    if (Object.keys(problems).length > 0) return;
    await onSaved(
      saved
        ? await request<Address>("PUT", `/api/addresses/${saved.id}`, input)
        : await request<Address>("POST", "/api/addresses", input),
    );
  });
  return (
    <div
      role="group"
      aria-label={saved ? `Edit ${saved.label}` : "New address"}
      ref={focusWhenShown}
      tabIndex={-1}
      className="outline-none"
    >
      <WithOptions>
        {(options) => (
          <form
            ref={form}
            noValidate
            onSubmit={(event) => {
              event.preventDefault();
              void submit();
            }}
            className="flex flex-col gap-5"
          >
            <Field label="Name of this address" error={problems.label}>
              {(control) => (
                <Input
                  {...control}
                  name="label"
                  maxLength={30}
                  placeholder="Office"
                  defaultValue={saved?.label}
                />
              )}
            </Field>
            <PlaceFields options={options} problems={problems} saved={saved} />
            <FormError error={error} secondsLeft={secondsLeft} />
            <div className="flex flex-wrap gap-2">
              <Button type="submit" disabled={isBusy} focusableWhenDisabled>
                {isBusy ? "Saving…" : "Save address"}
              </Button>
              <Button variant="outline" disabled={isBusy} onClick={onClose}>
                Back
              </Button>
            </div>
          </form>
        )}
      </WithOptions>
    </div>
  );
}
