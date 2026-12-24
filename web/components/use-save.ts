"use client";

import { useSubmit } from "@/components/form";
import { useSession } from "@/components/session";
import { ApiError } from "@/lib/api";

/** Like useSubmit, for someone who is signed in: if the session is over, they log in again. */
export function useSave(send: () => Promise<void>) {
  const { logInAgain } = useSession();
  return useSubmit(async () => {
    try {
      await send();
    } catch (error) {
      if (!(error instanceof ApiError) || error.code !== "NOT_AUTHENTICATED") throw error;
      await logInAgain();
    }
  });
}
