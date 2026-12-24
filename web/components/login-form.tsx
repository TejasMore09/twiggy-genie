"use client";

import { useState } from "react";

import { AuthLink, useLeaveWhenSignedIn } from "@/components/auth";
import { Field, FormError, PasswordInput, useFocusOnProblem, useSubmit } from "@/components/form";
import { useSession } from "@/components/session";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { request, type LoginInput } from "@/lib/api";
import { emailProblem } from "@/lib/sign-up";

export function LoginForm() {
  const { session, refresh } = useSession();
  const [problems, setProblems] = useState<{ email?: string; password?: string }>({});
  const form = useFocusOnProblem(problems);
  useLeaveWhenSignedIn();

  const { submit, error, isBusy, isWaiting, secondsLeft } = useSubmit(async () => {
    const data = new FormData(form.current!);
    const input: LoginInput = {
      email: String(data.get("email")).trim(),
      password: String(data.get("password")),
    };
    const email = emailProblem(input.email);
    const password = input.password ? undefined : "Enter your password.";
    setProblems({ email, password });
    if (email || password) return;
    await request("POST", "/api/auth/login", input);
    await refresh();
  });

  const expired = session.status === "signed-out" && session.expired;
  return (
    // "post", because a form that is sent before React has started would put the password into the
    // address of the page.
    <form
      ref={form}
      method="post"
      noValidate
      onSubmit={(event) => {
        event.preventDefault();
        void submit();
      }}
      className="flex flex-col gap-5"
    >
      {expired && <p role="status">Your session has ended. Log in again to continue.</p>}
      <Field label="Email" error={problems.email}>
        {(control) => (
          <Input {...control} name="email" type="email" autoComplete="email" spellCheck={false} />
        )}
      </Field>
      <Field label="Password" error={problems.password}>
        {(control) => <PasswordInput {...control} autoComplete="current-password" />}
      </Field>
      <FormError error={error} secondsLeft={secondsLeft} />
      <Button type="submit" disabled={isBusy || isWaiting}>
        {isBusy ? "Logging in…" : "Log in"}
      </Button>
      <p className="flex flex-wrap items-center gap-x-2">
        New here? <AuthLink path="/signup">Create an account</AuthLink>
      </p>
    </form>
  );
}
