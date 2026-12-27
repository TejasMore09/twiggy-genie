import type { Metadata } from "next";

import { GroupPage } from "@/components/group-page";

export const metadata: Metadata = { title: "Group order" };

/** As for one order: the page holds nothing but the id, and the browser asks for the rest. */
export function generateStaticParams() {
  return [];
}

export default async function Page({ params }: PageProps<"/group/[id]">) {
  const { id } = await params;
  return (
    <div className="mx-auto flex w-full max-w-2xl flex-1 flex-col gap-6 px-4 py-10">
      <GroupPage key={id} id={id} />
    </div>
  );
}
