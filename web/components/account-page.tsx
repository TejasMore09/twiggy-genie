"use client";

import Link from "next/link";
import { useSyncExternalStore } from "react";

import { Details } from "@/components/account-details";
import { Addresses } from "@/components/addresses";
import { DeleteAccount } from "@/components/delete-account";
import { Choice, FormError, useSubmit } from "@/components/form";
import { SignedInOnly, useSession } from "@/components/session";
import { Button, buttonVariants } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { currentTheme, setTheme, subscribeToTheme, THEMES, type Theme } from "@/lib/theme";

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
          <Addresses />
          <Connect />
          <Appearance />
          <SignOut />
          {!account.is_demo && <DeleteAccount />}
        </>
      )}
    </SignedInOnly>
  );
}

/** The keys and the guide have their own page, because visitors may read the guide too. */
function Connect() {
  return (
    <Card title="Your assistant" className="items-start gap-4">
      <h2 className="text-xl font-bold">Your assistant</h2>
      <p>Order from Claude, with the same cart and food rules.</p>
      <Link href="/account/connect" className={buttonVariants({ variant: "outline" })}>
        Connect an assistant
      </Link>
    </Card>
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
