import type { Metadata } from "next";

import { OrdersPage } from "@/components/orders-page";

export const metadata: Metadata = { title: "Orders" };

export default function Page() {
  return (
    <div className="mx-auto flex w-full max-w-2xl flex-1 flex-col gap-8 px-4 py-10">
      <h1 className="text-3xl font-bold">Orders</h1>
      <OrdersPage />
    </div>
  );
}
