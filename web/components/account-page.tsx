"use client";

import { useSyncExternalStore } from "react";

import { Choice, FormError, useSubmit } from "@/components/form";
import { SignedInOnly, useSession } from "@/components/session";
import { Button } from "@/components/ui/button";
import type { Account, Allergen } from "@/lib/api";
import { currentTheme, setTheme, subscribeToTheme, THEMES, type Theme } from "@/lib/theme";
import { ALLERGENS, DIETS, rupees } from "@/lib/words";

const THEME_NAMES: Record<Theme, string> = {
  system: "Same as my device",
  light: "Light",
  dark: "Dark",
};

export function AccountPage() {
  return (
    <SignedInOnly>
      {(account) => (
        <>
          <Details {...account} />
          <Appearance />
          <SignOut />
        </>
      )}
    </SignedInOnly>
  );
}

function Details({ email, profile }: Account) {
  const checked = profile.allergens.map((allergen) => ALLERGENS[allergen as Allergen]);
  const rows = [
    ["Name", profile.display_name],
    ["Email", email],
    ["Diet", DIETS[profile.diet].name],
    ["Allergies", checked.join(", ") || "None"],
    ["Not on our menus, check yourself", profile.unverified_allergens.join(", ")],
    ["Budget per order", profile.budget ? rupees(profile.budget) : "None"],
    ["Address", `${profile.address_line}, ${profile.locality}, ${profile.city}`],
  ];
  return (
    <dl className="flex flex-col divide-y rounded-lg border bg-card px-4">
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

function Appearance() {
  const theme = useSyncExternalStore(subscribeToTheme, currentTheme, () => "system" as const);
  return (
    <fieldset>
      <legend className="mb-3 font-heading text-xl font-bold">Appearance</legend>
      <div className="grid gap-2 sm:grid-cols-3">
        {THEMES.map((choice) => (
          <Choice
            key={choice}
            type="radio"
            name="theme"
            value={choice}
            label={THEME_NAMES[choice]}
            checked={theme === choice}
            onChange={() => setTheme(choice)}
          />
        ))}
      </div>
    </fieldset>
  );
}

function SignOut() {
  const { signOut } = useSession();
  const { submit, error, isBusy, secondsLeft } = useSubmit(signOut);
  return (
    <div className="flex flex-col items-start gap-3">
      <FormError error={error} secondsLeft={secondsLeft} />
      <Button variant="outline" disabled={isBusy} onClick={() => void submit()}>
        Sign out
      </Button>
    </div>
  );
}
