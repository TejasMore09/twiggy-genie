"use client";

import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { Suspense, useEffect } from "react";

import { useSession } from "@/components/session";
import { safeNext, withNext } from "@/lib/paths";

/** Sends everyone who is signed in to where they wanted to go, also right after login. */
export function useLeaveWhenSignedIn(): void {
  const { session } = useSession();
  const router = useRouter();
  const signedIn = session.status === "signed-in";
  useEffect(() => {
    if (signedIn) router.replace(safeNext(window.location.search));
  }, [signedIn, router]);
}

/** For someone who opened the link of a friend and has to log in first. */
export function Invitation() {
  return (
    <Suspense>
      <InvitationIfInvited />
    </Suspense>
  );
}

function InvitationIfInvited() {
  const isInvited = safeNext(useSearchParams().toString()).startsWith("/join/");
  return (
    isInvited && (
      <p className="rounded-lg bg-muted p-3">
        A friend invites you to order together. Log in or create an account, and you come back to
        the invitation.
      </p>
    )
  );
}

type Target = { path: "/login" | "/signup"; children: React.ReactNode };

/** A link between login and sign-up that keeps the page the user wanted to see. */
export function AuthLink(target: Target) {
  // The address is only known in the browser. The page itself stays a static file.
  return (
    <Suspense fallback={<AuthLinkTo {...target} href={target.path} />}>
      <AuthLinkWithNext {...target} />
    </Suspense>
  );
}

function AuthLinkWithNext(target: Target) {
  const next = safeNext(useSearchParams().toString());
  return <AuthLinkTo {...target} href={withNext(target.path, next)} />;
}

function AuthLinkTo({ href, children }: Target & { href: string }) {
  return (
    <Link
      href={href}
      className="inline-flex min-h-11 items-center font-medium text-primary underline underline-offset-4"
    >
      {children}
    </Link>
  );
}
