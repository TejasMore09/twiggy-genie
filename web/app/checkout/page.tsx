import type { Metadata } from "next";

import { CheckoutPage } from "@/components/checkout-page";

export const metadata: Metadata = { title: "Checkout" };

export default function Page() {
  return (
    <div className="mx-auto flex w-full max-w-2xl flex-1 flex-col gap-6 px-4 py-10">
      <h1 className="text-3xl font-bold">Checkout</h1>
      <CheckoutPage />
    </div>
  );
}
