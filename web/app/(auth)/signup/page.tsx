import type { Metadata } from "next";

import { SignUpForm } from "@/components/sign-up-form";

export const metadata: Metadata = { title: "Create an account" };

export default function SignUpPage() {
  return (
    <div className="mx-auto flex w-full max-w-xl flex-1 flex-col gap-6 px-4 py-8 sm:py-14">
      <div className="flex flex-col gap-2">
        <h1 className="text-3xl font-bold">Create your account</h1>
        <p className="text-muted-foreground">
          One page, and Genie knows what you eat and where you are. This is a demo, so please use a
          password that you use nowhere else.
        </p>
      </div>
      <SignUpForm />
    </div>
  );
}
