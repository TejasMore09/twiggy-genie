"use client";

import { CartPanel } from "@/components/cart";
import { Chat } from "@/components/chat";
import { SignedInOnly } from "@/components/session";

export function Home() {
  return (
    <SignedInOnly className="mx-auto w-full max-w-2xl px-4 py-10">
      {(account) => (
        <div className="flex flex-1">
          <Chat account={account} />
          <CartPanel />
        </div>
      )}
    </SignedInOnly>
  );
}
