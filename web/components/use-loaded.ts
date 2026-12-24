"use client";

import { useCallback, useEffect, useState } from "react";

import { useSession } from "@/components/session";
import { ApiError, request } from "@/lib/api";

/** What a page reads from the API when it opens. */
export function useLoaded<T>(path: string) {
  const { logInAgain } = useSession();
  const [value, setValue] = useState<T | null>(null);
  const [error, setError] = useState<ApiError | null>(null);
  const [attempt, setAttempt] = useState(0);
  useEffect(() => {
    let isGone = false;
    request<T>("GET", path)
      .then((found) => !isGone && setValue(found))
      .catch((error) => {
        if (!(error instanceof ApiError)) throw error;
        if (isGone) return;
        if (error.code === "NOT_AUTHENTICATED") void logInAgain();
        else setError(error);
      });
    return () => {
      isGone = true;
    };
  }, [path, attempt, logInAgain]);
  const retry = useCallback(() => {
    setError(null);
    setAttempt((count) => count + 1);
  }, []);
  return { value, setValue, error, retry };
}
