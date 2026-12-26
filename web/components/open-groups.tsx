"use client";

import { ChevronRight } from "lucide-react";
import Link from "next/link";

import { useLoaded } from "@/components/use-loaded";
import type { GroupSummary } from "@/lib/api";

/** The way back to a group order that is still going on. Most people have none, and see nothing. */
export function OpenGroups() {
  const { value: groups } = useLoaded<GroupSummary[]>("/api/groups");
  if (!groups?.length) return null;
  return (
    <section aria-label="Group orders" className="flex flex-col gap-3">
      <h2 className="text-xl font-bold">Group orders</h2>
      <ul className="flex flex-col gap-3">
        {groups.map(({ id, restaurant, host_name, is_host, status }) => (
          <li key={id}>
            <Link
              href={`/group/${id}`}
              className="flex min-h-14 items-center gap-3 rounded-xl border bg-card p-4 hover:bg-muted"
            >
              <span className="flex min-w-0 flex-1 flex-col">
                <span className="font-semibold">{restaurant}</span>
                <span className="text-sm">
                  {is_host ? "You invited friends" : `${host_name} invited you`}
                  {status === "open" ? ", still open" : ", not ordered yet"}
                </span>
              </span>
              <ChevronRight aria-hidden className="size-5 shrink-0 text-muted-foreground" />
            </Link>
          </li>
        ))}
      </ul>
    </section>
  );
}
