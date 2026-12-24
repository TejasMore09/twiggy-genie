"use client";

import { useState } from "react";

import {
  Field,
  focusWhenShown,
  FormError,
  PasswordInput,
  useFocusOnProblem,
} from "@/components/form";
import { forgetUser } from "@/components/session";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { useSave } from "@/components/use-save";
import { ApiError, request } from "@/lib/api";
import type { Problems } from "@/lib/profile-form";

export function DeleteAccount() {
  const [step, setStep] = useState<"start" | "asking" | "kept">("start");
  const [problems, setProblems] = useState<Problems>({});
  const form = useFocusOnProblem(problems);
  const { submit, error, isBusy, isWaiting, secondsLeft } = useSave(async () => {
    const password = String(new FormData(form.current!).get("password") ?? "");
    if (!password) return setProblems({ password: "Enter your password." });
    try {
      await request("POST", "/api/account/delete", { password });
    } catch (error) {
      if (!(error instanceof ApiError) || error.code !== "WRONG_PASSWORD") throw error;
      return setProblems({ password: error.message });
    }
    forgetUser();
  });
  return (
    <Card title="Delete account" className="items-start gap-4">
      <h2 className="text-xl font-bold">Delete account</h2>
      <p>
        This deletes your details, addresses, orders, chats and access keys at once. It cannot be
        undone.
      </p>
      {step === "asking" ? (
        <form
          ref={form}
          method="post"
          noValidate
          onSubmit={(event) => {
            event.preventDefault();
            void submit();
          }}
          className="flex w-full flex-col gap-4"
        >
          <Field label="Your password" error={problems.password}>
            {(control) => (
              <PasswordInput {...control} autoFocus autoComplete="current-password" />
            )}
          </Field>
          <FormError error={error} secondsLeft={secondsLeft} />
          <div className="flex flex-wrap gap-2">
            <Button type="submit" disabled={isBusy || isWaiting} focusableWhenDisabled>
              {isBusy ? "Deleting…" : "Delete everything"}
            </Button>
            <Button variant="outline" disabled={isBusy} onClick={() => setStep("kept")}>
              Keep my account
            </Button>
          </div>
        </form>
      ) : (
        <Button
          ref={step === "kept" ? focusWhenShown : undefined}
          variant="outline"
          onClick={() => setStep("asking")}
        >
          Delete my account
        </Button>
      )}
    </Card>
  );
}
