"use client";

import { BesideCart } from "@/components/cart";
import { Chat } from "@/components/chat";
import { SignedInOnly } from "@/components/session";

export function Home() {
  return (
    <SignedInOnly className="mx-auto w-full max-w-2xl px-4 py-10">
      {(account) => (
        <BesideCart>
          <Chat account={account} />
        </BesideCart>
      )}
    </SignedInOnly>
  );
}
