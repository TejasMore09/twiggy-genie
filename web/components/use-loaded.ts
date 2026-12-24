"use client";

import { useCallback, useEffect, useState } from "react";

import { useSession } from "@/components/session";
import { ApiError, request } from "@/lib/api";

/**
 * What a page reads from the API when it opens. For another path it reads again, and until the
 * answer is there it keeps the old value and `isLoading` is true.
 */
export function useLoaded<T>(path: string) {
  const { logInAgain } = useSession();
  const [value, setValue] = useState<T | null>(null);
  const [error, setError] = useState<ApiError | null>(null);
  const [attempt, setAttempt] = useState(0);
  const wanted = `${attempt} ${path}`;
  const [answered, setAnswered] = useState("");
  useEffect(() => {
    let isGone = false;
    request<T>("GET", path)
      .then((found) => {
        if (isGone) return;
        setValue(found);
        setError(null);
        setAnswered(wanted);
      })
      .catch((error) => {
        if (!(error instanceof ApiError)) throw error;
        if (isGone) return;
        if (error.code === "NOT_AUTHENTICATED") return logInAgain();
        setError(error);
        setAnswered(wanted);
      });
    return () => {
      isGone = true;
    };
  }, [path, wanted, logInAgain]);
  const retry = useCallback(() => {
    setError(null);
    setAttempt((count) => count + 1);
  }, []);
  return { value, setValue, error, retry, isLoading: answered !== wanted };
}
