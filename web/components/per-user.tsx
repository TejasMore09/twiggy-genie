"use client";

import { CartProvider } from "@/components/cart-state";
import { ChatProvider } from "@/components/chat-state";
import { useSession } from "@/components/session";

/** The cart and the chat of whoever is signed in. For another user, both start from nothing. */
export function PerUser({ children }: { children: React.ReactNode }) {
  const { session } = useSession();
  const email = session.status === "signed-in" ? session.account.email : null;
  return (
    <CartProvider key={email} isSignedIn={email !== null}>
      <ChatProvider isSignedIn={email !== null}>{children}</ChatProvider>
    </CartProvider>
  );
}
