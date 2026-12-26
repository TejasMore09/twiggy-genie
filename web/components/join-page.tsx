"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";

import { FormError } from "@/components/form";
import { SignedInOnly } from "@/components/session";
import { Button, buttonVariants } from "@/components/ui/button";
import { useSave } from "@/components/use-save";
import { request, type Group } from "@/lib/api";

/** Where the link of a group order leads. Someone without an account logs in and comes back. */
export function JoinPage({ code }: { code: string }) {
  return (
    <>
      <h1 className="text-3xl font-bold">Order with friends</h1>
      <SignedInOnly>{() => <Join code={code} />}</SignedInOnly>
    </>
  );
}

function Join({ code }: { code: string }) {
  const router = useRouter();
  const { submit, error, isBusy, secondsLeft } = useSave(async () => {
    const group = await request<Group>("POST", "/api/groups/join", { code });
    router.replace(`/group/${group.id}`);
  });
  // For these, trying again would not help.
  const isUseless = error?.code === "NOT_FOUND" || error?.code === "GROUP_FULL";
  return (
    <div className="flex flex-col items-start gap-4">
      <p>A friend invites you to choose your food together. Your friend orders for everybody.</p>
      <p>
        The others will see your first name and the dishes you choose. They never see your address,
        your food rules or your orders.
      </p>
      <FormError error={error} secondsLeft={secondsLeft} />
      {isUseless ? (
        <Link href="/" className={buttonVariants()}>
          Go to the home page
        </Link>
      ) : (
        <Button disabled={isBusy} focusableWhenDisabled onClick={() => void submit()}>
          {isBusy ? "Joining" : "Join the group order"}
        </Button>
      )}
    </div>
  );
}
