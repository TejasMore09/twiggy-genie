"use client";

import { useState } from "react";

import { AuthLink, useLeaveWhenSignedIn } from "@/components/auth";
import { Field, FormError, PasswordInput, useFocusOnProblem, useSubmit } from "@/components/form";
import { FoodFields, NameField, PlaceFields, WithOptions } from "@/components/profile-fields";
import { useSession } from "@/components/session";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { ApiError, request } from "@/lib/api";
import type { Problems } from "@/lib/profile-form";
import { readSignUp } from "@/lib/sign-up";

export function SignUpForm() {
  const { refresh } = useSession();
  const [problems, setProblems] = useState<Problems>({});
  const form = useFocusOnProblem(problems);
  useLeaveWhenSignedIn();

  const { submit, error, isBusy, isWaiting, secondsLeft } = useSubmit(async () => {
    const { input, problems } = readSignUp(new FormData(form.current!));
    setProblems(problems);
    if (Object.keys(problems).length > 0) return;
    try {
      await request("POST", "/api/auth/signup", input);
    } catch (error) {
      if (!(error instanceof ApiError) || error.code !== "EMAIL_TAKEN") throw error;
      setProblems({ email: error.message });
      return;
    }
    await refresh();
  });

  return (
    <form
      ref={form}
      method="post"
      noValidate
      onSubmit={(event) => {
        event.preventDefault();
        void submit();
      }}
      className="flex flex-col gap-10"
    >
      <section className="flex flex-col gap-5">
        <h2 className="text-xl font-bold">Your login</h2>
        <NameField problems={problems} />
        <Field label="Email" error={problems.email}>
          {(control) => (
            <Input {...control} name="email" type="email" autoComplete="email" spellCheck={false} />
          )}
        </Field>
        <Field label="Password" hint="At least 8 characters" error={problems.password}>
          {(control) => <PasswordInput {...control} autoComplete="new-password" />}
        </Field>
      </section>

      <WithOptions>
        {(options) => (
          <>
            <section className="flex flex-col gap-5">
              <div className="flex flex-col gap-1">
                <h2 className="text-xl font-bold">What you eat</h2>
                <p className="text-muted-foreground">Genie checks every dish against this.</p>
              </div>
              <FoodFields options={options} problems={problems} />
            </section>
            <section className="flex flex-col gap-5">
              <h2 className="text-xl font-bold">Where we deliver</h2>
              <PlaceFields options={options} problems={problems} />
            </section>
            <div className="flex flex-col gap-4">
              <FormError error={error} secondsLeft={secondsLeft} />
              <Button type="submit" disabled={isBusy || isWaiting}>
                {isBusy ? "Creating your account…" : "Create account"}
              </Button>
            </div>
          </>
        )}
      </WithOptions>
      <p className="flex flex-wrap items-center gap-x-2">
        Already have an account? <AuthLink path="/login">Log in</AuthLink>
      </p>
    </form>
  );
}
