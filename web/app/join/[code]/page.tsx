import type { Metadata } from "next";

import { JoinPage } from "@/components/join-page";

export const metadata: Metadata = {
  title: "Order with friends",
  // Whoever has the link can join, so it must not end up in a search engine or in the logs of
  // another site.
  robots: { index: false },
  referrer: "no-referrer",
};

export default async function Page({ params }: PageProps<"/join/[code]">) {
  const { code } = await params;
  return (
    <div className="mx-auto flex w-full max-w-md flex-1 flex-col gap-6 px-4 py-10 sm:py-14">
      <JoinPage code={code} />
    </div>
  );
}
