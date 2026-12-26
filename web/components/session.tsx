"use client";

import { usePathname, useRouter } from "next/navigation";
import { createContext, use, useCallback, useEffect, useMemo, useRef, useState } from "react";

import { Problem, Waiting } from "@/components/states";
import { ApiError, request, type Account } from "@/lib/api";
import { rememberSignedIn, RETURNING_KEY } from "@/lib/first-paint";
import { withNext } from "@/lib/paths";
import { rememberChat } from "@/lib/remembered-chat";
import { rememberReplyLanguage } from "@/lib/reply-language";

type Session =
  | { status: "loading" }
  | { status: "signed-out"; expired: boolean }
  | { status: "signed-in"; account: Account }
  | { status: "failed"; message: string };

type SessionValue = {
  session: Session;
  /** Ask the server again who is signed in. Used after login, and to retry. */
  refresh: () => Promise<void>;
  /** For an answer that says the session is over: log in, and come back to this page. */
  logInAgain: () => Promise<void>;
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

/** For someone who has signed out, or whose account is gone. */
export function forgetUser(): void {
  rememberSignedIn(false);
  rememberChat(null);
  rememberReplyLanguage("match");
  // A full page load, so that nothing about this user stays in memory.
  // eslint-disable-next-line @next/next/no-location-assign-relative-destination
  window.location.assign("/");
}

export function SessionProvider({ children }: { children: React.ReactNode }) {
  const [session, setSession] = useState<Session>({ status: "loading" });
  const router = useRouter();

  const refresh = useCallback(async () => setSession(await askWhoIsSignedIn()), []);
  // The cart and the chat may both find out at the same moment.
  const leaving = useRef<Promise<void> | null>(null);
  const logInAgain = useCallback(async () => {
    if (!leaving.current) {
      // Read here and not with a hook, so that this function stays the same on every page.
      router.push(withNext("/login", window.location.pathname + window.location.search));
      leaving.current = refresh().finally(() => (leaving.current = null));
    }
    await leaving.current;
  }, [router, refresh]);
  const signOut = useCallback(async () => {
    await request("POST", "/api/auth/logout");
    forgetUser();
  }, []);

  useEffect(() => {
    askWhoIsSignedIn().then(setSession);
  }, []);

  const value = useMemo(
    () => ({ session, refresh, logInAgain, signOut }),
    [session, refresh, logInAgain, signOut],
  );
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
export function SignedInOnly({
  className,
  children,
}: {
  /** For what is shown until the account is known. */
  className?: string;
  children: (account: Account) => React.ReactNode;
}) {
  const { session, refresh } = useSession();
  const router = useRouter();
  const pathname = usePathname();
  const signedOut = session.status === "signed-out";

  useEffect(() => {
    // The home page has its own version for people without an account.
    if (!signedOut || pathname === "/") return;
    router.replace(withNext("/login", pathname + window.location.search));
  }, [signedOut, pathname, router]);

  if (session.status === "signed-in") return children(session.account);
  return (
    <div className={className}>
      {session.status === "failed" ? (
        <Problem message={session.message} onRetry={refresh} />
      ) : (
        <Waiting />
      )}
    </div>
  );
}
