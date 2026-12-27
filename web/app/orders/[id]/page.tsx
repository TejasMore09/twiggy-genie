import type { Metadata } from "next";

import { OrderPage } from "@/components/order-page";

export const metadata: Metadata = { title: "Your order" };

/** No order is known when the site is built. Each page is made once, when it is first opened, and
 * holds nothing but the id. The browser asks the API for the rest, as on every other page. */
export function generateStaticParams() {
  return [];
}

export default async function Page({ params }: PageProps<"/orders/[id]">) {
  const { id } = await params;
  return (
    <div className="mx-auto flex w-full max-w-2xl flex-1 flex-col gap-6 px-4 pt-6 pb-10">
      <OrderPage key={id} id={id} />
    </div>
  );
}
