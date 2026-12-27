import type { Metadata } from "next";

import { Invitation } from "@/components/auth";
import { DemoLogins } from "@/components/demo-logins";
import { LoginForm } from "@/components/login-form";
import { GenieAvatar } from "@/components/logo";

export const metadata: Metadata = { title: "Log in" };

export default function LoginPage() {
  return (
    <div className="mx-auto flex w-full max-w-md flex-1 flex-col gap-6 px-4 py-10 sm:py-14">
      <div className="flex items-center gap-4">
        <GenieAvatar className="size-14" />
        <h1 className="text-3xl font-bold">Welcome back</h1>
      </div>
      <Invitation />
      <LoginForm />
      <DemoLogins />
    </div>
  );
}
