"use client";

import { FormError, useSubmit } from "@/components/form";
import { useSession } from "@/components/session";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { request, type LoginInput } from "@/lib/api";
import { DEMO_LOGINS, DEMO_PASSWORD } from "@/lib/demo-logins";

/** For somebody who wants to look around without an account of their own. */
export function DemoLogins() {
  const { refresh } = useSession();
  const { submit, error, isBusy, isWaiting, secondsLeft } = useSubmit(async () => {
    const input: LoginInput = { email: DEMO_LOGINS[0].email, password: DEMO_PASSWORD };
    await request("POST", "/api/auth/login", input);
    await refresh();
  });
  return (
    <Card title="Try a demo account" className="w-full border-2 border-primary">
      <h2 className="text-xl font-bold">Try a demo account</h2>
      <Button disabled={isBusy || isWaiting} onClick={() => void submit()}>
        {isBusy ? "Logging in…" : "Log in as veg demo"}
      </Button>
      <FormError error={error} secondsLeft={secondsLeft} />
      <p>
        Or log in with one of these. The password is{" "}
        <code className="rounded bg-muted px-1.5 py-0.5 text-sm">{DEMO_PASSWORD}</code>
      </p>
      <ul className="flex flex-col divide-y">
        {DEMO_LOGINS.map(({ email, eats, city }) => (
          <li key={email} className="flex flex-col py-2">
            <span className="font-medium wrap-anywhere">{email}</span>
            <span className="text-sm text-muted-foreground">
              {eats}, {city}
            </span>
          </li>
        ))}
      </ul>
    </Card>
  );
}
