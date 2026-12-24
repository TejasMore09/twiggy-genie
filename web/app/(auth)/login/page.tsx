import type { Metadata } from "next";

import { LoginForm } from "@/components/login-form";

export const metadata: Metadata = { title: "Log in" };

export default function LoginPage() {
  return (
    <div className="mx-auto flex w-full max-w-md flex-1 flex-col gap-6 px-4 py-8 sm:py-14">
      <h1 className="text-3xl font-bold">Welcome back</h1>
      <LoginForm />
    </div>
  );
}
