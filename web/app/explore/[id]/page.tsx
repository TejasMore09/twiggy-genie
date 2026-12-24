import type { Metadata } from "next";

import { MenuPage } from "@/components/menu-page";

export const metadata: Metadata = { title: "Menu" };

/** As with an order: each page is made when it is first opened, and holds nothing but the id. */
export function generateStaticParams() {
  return [];
}

export default async function Page({ params }: PageProps<"/explore/[id]">) {
  const { id } = await params;
  return <MenuPage key={id} id={id} />;
}
