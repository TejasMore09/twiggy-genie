"use client";

import { GenieAvatar } from "@/components/logo";
import { Button } from "@/components/ui/button";

export default function ErrorPage({ retry }: { error: unknown; retry: () => void }) {
  return (
    <div className="mx-auto flex w-full max-w-xl flex-1 flex-col items-start justify-center gap-4 px-4 py-16">
      <GenieAvatar className="size-16" />
      <h1 className="text-3xl font-bold">Something went wrong on this page</h1>
      <p>Your cart and your orders are safe.</p>
      <Button onClick={() => retry()}>Try again</Button>
    </div>
  );
}
