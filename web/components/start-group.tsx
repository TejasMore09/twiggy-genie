"use client";

import { Users } from "lucide-react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState } from "react";

import { focusWhenShown, FormError } from "@/components/form";
import { Problem, Waiting } from "@/components/states";
import { Button } from "@/components/ui/button";
import { useLoaded } from "@/components/use-loaded";
import { useSave } from "@/components/use-save";
import { request, type Group, type GroupRules } from "@/lib/api";

/** On the page of a restaurant. The host reads what friends will see before there is a link. */
export function StartGroup({ restaurantId }: { restaurantId: string }) {
  const [step, setStep] = useState<"start" | "asking" | "kept">("start");
  if (step === "asking") {
    return <Question restaurantId={restaurantId} onLeave={() => setStep("kept")} />;
  }
  return (
    <Button
      ref={step === "kept" ? focusWhenShown : undefined}
      variant="outline"
      className="self-start"
      onClick={() => setStep("asking")}
    >
      <Users aria-hidden />
      Order with friends
    </Button>
  );
}

function Question({ restaurantId, onLeave }: { restaurantId: string; onLeave: () => void }) {
  const router = useRouter();
  const { value: rules, error: failed, retry } = useLoaded<GroupRules>("/api/groups/rules");
  const { submit, error, isBusy, secondsLeft } = useSave(async () => {
    const group = await request<Group>("POST", "/api/groups", { restaurant_id: restaurantId });
    router.push(`/group/${group.id}`);
  });
  return (
    <section
      aria-label="Order with friends"
      ref={focusWhenShown}
      tabIndex={-1}
      className="flex flex-col items-start gap-3 rounded-xl border bg-card p-4 outline-none"
    >
      <h2 className="text-xl font-bold">Order with friends</h2>
      <p>
        You get a link for up to 9 friends. They log in and choose their own dishes, and you order
        for everybody. The link works for 3 hours.
      </p>
      {failed ? (
        <Problem message={failed.message} onRetry={retry} />
      ) : rules ? (
        <>
          <div>
            <p className="font-medium">Your friends will see:</p>
            <ul className="list-disc pl-5">
              <li>your first name and the dishes you choose</li>
              <li>
                the food rules for this order, taken from your profile:{" "}
                <strong className="wrap-anywhere">{rules.text}</strong>
              </li>
            </ul>
          </div>
          <p>They never see your address, budget, phone number or other orders.</p>
          <FormError error={error} secondsLeft={secondsLeft} />
          {error?.code === "GROUP_ALREADY_OPEN" && (
            <Link
              href="/orders"
              className="inline-flex min-h-11 items-center font-medium text-primary underline underline-offset-4"
            >
              See your group orders
            </Link>
          )}
          <div className="flex flex-wrap gap-2">
            <Button disabled={isBusy} focusableWhenDisabled onClick={() => void submit()}>
              {isBusy ? "Making the link" : "Make the link"}
            </Button>
            <Button variant="outline" disabled={isBusy} onClick={onLeave}>
              Not now
            </Button>
          </div>
        </>
      ) : (
        <Waiting />
      )}
    </section>
  );
}
