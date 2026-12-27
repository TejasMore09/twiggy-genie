"use client";

import { useRef, useState } from "react";

import { useCart } from "@/components/cart-state";
import { Choice, Field, focusWhenShown, FormError, useFocusOnProblem } from "@/components/form";
import { FoodFields, NameField, WithOptions } from "@/components/profile-fields";
import { useSession } from "@/components/session";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { useSave } from "@/components/use-save";
import { request, type Account, type Allergen, type PaymentMethod, type Profile } from "@/lib/api";
import { readProfile, type Problems } from "@/lib/profile-form";
import { ALLERGENS, DIETS, PAYMENT_METHODS, phoneNumber, rupees } from "@/lib/words";

const PAYMENTS = Object.entries(PAYMENT_METHODS) as [PaymentMethod, string][];

export function Details({ email, profile, is_demo }: Account) {
  const { refresh } = useSession();
  const { refresh: refreshCart } = useCart();
  const [isEditing, setIsEditing] = useState(false);
  const [news, setNews] = useState("");
  const box = useRef<HTMLElement>(null);
  const close = (news = "") => {
    setIsEditing(false);
    setNews(news);
    box.current?.focus();
  };
  return (
    <Card ref={box} tabIndex={-1} title="Your details" className="gap-4 outline-none">
      <h2 className="text-xl font-bold">Your details</h2>
      <p role="status" className="empty:hidden">
        {news}
      </p>
      {isEditing ? (
        <Form
          email={email}
          profile={profile}
          onClose={() => close()}
          onSaved={async () => {
            // The cart shows which dishes no longer fit.
            await Promise.all([refresh(), refreshCart()]);
            close("Saved.");
          }}
        />
      ) : (
        <>
          <Facts email={email} profile={profile} />
          {is_demo ? (
            <DemoNote />
          ) : (
            <Button
              variant="outline"
              className="self-start"
              onClick={() => {
                setNews("");
                setIsEditing(true);
              }}
            >
              Edit your details
            </Button>
          )}
        </>
      )}
    </Card>
  );
}

/** Many people share a demo account, and the server refuses these changes. */
function DemoNote() {
  return (
    <p className="text-muted-foreground">
      This is a shared demo account, so it cannot be changed or deleted. Create your own account to
      try that.
    </p>
  );
}

function Facts({ email, profile }: Pick<Account, "email" | "profile">) {
  const checked = profile.allergens.map((allergen) => ALLERGENS[allergen as Allergen]);
  const notVerified = <span className="text-muted-foreground"> (not verified)</span>;
  const rows: [string, React.ReactNode][] = [
    ["Name", profile.display_name],
    ["Email", email && <>{email}{notVerified}</>],
    ["Phone", profile.phone ? <>{phoneNumber(profile.phone)}{notVerified}</> : "None"],
    ["Diet", DIETS[profile.diet].name],
    ["Allergies", checked.join(", ") || "None"],
    ["Not on our menus, check yourself", profile.unverified_allergens.join(", ")],
    ["Budget per order", profile.budget ? rupees(profile.budget) : "None"],
    ["Payment", `${PAYMENT_METHODS[profile.payment_preference]} (demo, nothing is charged)`],
  ];
  return (
    <dl className="flex flex-col divide-y border-y">
      {rows
        .filter(([, value]) => value)
        .map(([name, value]) => (
          <div key={name} className="flex flex-col gap-0.5 py-3 sm:flex-row sm:gap-4">
            <dt className="text-muted-foreground sm:w-48 sm:shrink-0">{name}</dt>
            <dd className="min-w-0 wrap-anywhere">{value}</dd>
          </div>
        ))}
    </dl>
  );
}

function Form({
  email,
  profile,
  onClose,
  onSaved,
}: {
  email: string | null;
  profile: Profile;
  onClose: () => void;
  onSaved: () => Promise<void>;
}) {
  const [problems, setProblems] = useState<Problems>({});
  const form = useFocusOnProblem(problems);
  const { submit, error, isBusy, secondsLeft } = useSave(async () => {
    const { input, problems } = readProfile(new FormData(form.current!));
    setProblems(problems);
    if (Object.keys(problems).length > 0) return;
    await request("PUT", "/api/profile", input);
    await onSaved();
  });
  return (
    <div
      role="group"
      aria-label="Edit your details"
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
            className="flex flex-col gap-6"
          >
            <NameField problems={problems} saved={profile} />
            <Field label="Email" hint="This is your login, so it cannot be changed.">
              {(control) => <Input {...control} value={email ?? ""} readOnly />}
            </Field>
            <Field
              label="Phone (optional)"
              hint="An Indian mobile number. We do not verify it, and Genie never sees it."
              error={problems.phone}
            >
              {(control) => (
                <Input
                  {...control}
                  name="phone"
                  type="tel"
                  autoComplete="tel"
                  maxLength={30}
                  defaultValue={profile.phone ? phoneNumber(profile.phone) : ""}
                />
              )}
            </Field>
            <FoodFields options={options} problems={problems} saved={profile} />
            <fieldset>
              <legend className="mb-2 font-medium">How you like to pay</legend>
              <p className="mb-2 text-sm text-muted-foreground">
                Only a label on your orders. This is a demo, and nothing is ever charged.
              </p>
              <div className="grid gap-2 sm:grid-cols-2">
                {PAYMENTS.map(([method, name]) => (
                  <Choice
                    key={method}
                    type="radio"
                    name="payment"
                    value={method}
                    label={name}
                    defaultChecked={profile.payment_preference === method}
                  />
                ))}
              </div>
            </fieldset>
            <FormError error={error} secondsLeft={secondsLeft} />
            <div className="flex flex-wrap gap-2">
              <Button type="submit" disabled={isBusy} focusableWhenDisabled>
                {isBusy ? "Saving…" : "Save"}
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
