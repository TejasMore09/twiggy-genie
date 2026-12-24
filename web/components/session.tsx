"use client";

import { usePathname, useRouter } from "next/navigation";
import { createContext, use, useCallback, useEffect, useMemo, useState } from "react";

import { Problem, Waiting } from "@/components/states";
import { ApiError, request, type Account } from "@/lib/api";
import { rememberSignedIn, RETURNING_KEY } from "@/lib/first-paint";
import { withNext } from "@/lib/paths";

type Session =
  | { status: "loading" }
  | { status: "signed-out"; expired: boolean }
  | { status: "signed-in"; account: Account }
  | { status: "failed"; message: string };

type SessionValue = {
  session: Session;
  /** Ask the server again who is signed in. Used after login, and to retry. */
  refresh: () => Promise<void>;
  signOut: () => Promise<void>;
};

const SessionContext = createContext<SessionValue | null>(null);

export function useSession(): SessionValue {
  const value = use(SessionContext);
  if (!value) throw new Error("useSession needs a SessionProvider");
  return value;
}

/** The cookie is not readable from JavaScript, so the server has to say who is signed in. */
async function askWhoIsSignedIn(): Promise<Session> {
  try {
    const account = await request<Account>("GET", "/api/me");
    rememberSignedIn(true);
    return { status: "signed-in", account };
  } catch (error) {
    if (!(error instanceof ApiError)) throw error;
    if (error.code !== "NOT_AUTHENTICATED") return { status: "failed", message: error.message };
    const expired = wasSignedIn();
    rememberSignedIn(false);
    return { status: "signed-out", expired };
  }
}

function wasSignedIn(): boolean {
  try {
    return localStorage.getItem(RETURNING_KEY) !== null;
  } catch {
    return false;
  }
}

export function SessionProvider({ children }: { children: React.ReactNode }) {
  const [session, setSession] = useState<Session>({ status: "loading" });

  const refresh = useCallback(async () => setSession(await askWhoIsSignedIn()), []);
  const signOut = useCallback(async () => {
    await request("POST", "/api/auth/logout");
    rememberSignedIn(false);
    // A full page load, so that nothing about this user stays in memory.
    // eslint-disable-next-line @next/next/no-location-assign-relative-destination
    window.location.assign("/");
  }, []);

  useEffect(() => {
    askWhoIsSignedIn().then(setSession);
  }, []);

  const value = useMemo(() => ({ session, refresh, signOut }), [session, refresh, signOut]);
  return <SessionContext value={value}>{children}</SessionContext>;
}

/**
 * Shows one of two versions of a part of the page. Until the server has answered, both are in the
 * page and the hint from lib/first-paint.ts decides which one is visible.
 */
export function BySession({
  signedIn,
  signedOut,
}: {
  signedIn: React.ReactNode;
  signedOut: React.ReactNode;
}) {
  const { status } = useSession().session;
  if (status === "signed-in") return signedIn;
  if (status === "signed-out") return signedOut;
  return (
    <>
      <div className="contents returning:hidden">{signedOut}</div>
      <div className="hidden returning:contents">{signedIn}</div>
    </>
  );
}

/** For pages that need an account. Everyone else goes to the login page and comes back. */
export function SignedInOnly({ children }: { children: (account: Account) => React.ReactNode }) {
  const { session, refresh } = useSession();
  const router = useRouter();
  const pathname = usePathname();
  const signedOut = session.status === "signed-out";

  useEffect(() => {
    // The home page has its own version for people without an account.
    if (signedOut && pathname !== "/") router.replace(withNext("/login", pathname));
  }, [signedOut, pathname, router]);

  if (session.status === "signed-in") return children(session.account);
  if (session.status === "failed") {
    return <Problem message={session.message} onRetry={refresh} />;
  }
  return <Waiting />;
}
