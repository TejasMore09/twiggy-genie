"use client";

import { Compass, House, ReceiptText, UserRound } from "lucide-react";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { useEffect, useSyncExternalStore } from "react";

import { CartBar } from "@/components/cart";
import { Logo } from "@/components/logo";
import { BySession, useSession } from "@/components/session";
import { buttonVariants } from "@/components/ui/button";
import { watchKeyboard } from "@/lib/keyboard";
import { cn } from "@/lib/utils";

const SECTIONS = [
  { href: "/", name: "Home", Icon: House },
  { href: "/explore", name: "Explore", Icon: Compass },
  { href: "/orders", name: "Orders", Icon: ReceiptText },
  { href: "/account", name: "Account", Icon: UserRound },
];

/** The chat has the bar above its message field, and the checkout shows the whole cart. In a group
 * order, the own cart next to everybody's dishes would only confuse. */
function hasCartBar(pathname: string): boolean {
  return pathname !== "/" && pathname !== "/checkout" && !/^\/(group|join)\//.test(pathname);
}

/** What is around every page: navigation, the offline notice and the place for the content. */
export function Frame({ children }: { children: React.ReactNode }) {
  const { status } = useSession().session;
  const pathname = usePathname();
  useEffect(() => watchKeyboard(), []);
  return (
    <div
      className={cn(
        "flex min-h-dvh flex-col",
        status === "signed-in" && "lg:flex-row",
        (status === "loading" || status === "failed") && "returning:lg:flex-row",
      )}
    >
      <a
        href="#content"
        className="sr-only focus:not-sr-only focus:absolute focus:z-20 focus:m-2 focus:rounded-md focus:bg-card focus:p-3"
      >
        Skip to content
      </a>
      <BySession signedIn={<Sections />} signedOut={<WelcomeHeader />} />
      <main id="content" tabIndex={-1} className="flex min-w-0 flex-1 flex-col outline-none">
        <OfflineNotice />
        {children}
        {status === "signed-in" && hasCartBar(pathname) && (
          // It takes its own room below the content, and nothing shines through around it.
          <div className="sticky bottom-(--bottom-edge) mt-auto bg-background lg:hidden">
            <div className="mx-auto flex w-full max-w-2xl flex-col px-4 pt-2 pb-3 empty:hidden">
              <CartBar />
            </div>
          </div>
        )}
      </main>
    </div>
  );
}

/** A bar at the bottom on a phone, where the thumb is. A rail on the left on a wide screen. */
function Sections() {
  const pathname = usePathname();
  return (
    <nav
      aria-label="Main"
      className="sticky bottom-0 z-10 order-last border-t bg-card pb-[env(safe-area-inset-bottom)] short:static keyboard:hidden lg:top-0 lg:order-none lg:h-dvh lg:w-56 lg:border-t-0 lg:border-r lg:p-4"
    >
      <div className="hidden pb-6 lg:block">
        <Logo />
      </div>
      <ul className="flex lg:flex-col lg:gap-1">
        {SECTIONS.map(({ href, name, Icon }) => (
          <li key={href} className="flex-1">
            <Link
              href={href}
              // One order belongs to Orders.
              aria-current={
                pathname === href || pathname.startsWith(`${href}/`) ? "page" : undefined
              }
              className="flex min-h-14 flex-col items-center justify-center gap-0.5 rounded-md text-sm font-medium text-muted-foreground -outline-offset-2 hover:text-foreground aria-[current=page]:text-primary lg:min-h-11 lg:flex-row lg:justify-start lg:gap-3 lg:px-3 lg:text-base lg:hover:bg-muted lg:aria-[current=page]:bg-muted"
            >
              <Icon aria-hidden className="size-5" />
              {name}
            </Link>
          </li>
        ))}
      </ul>
    </nav>
  );
}

function WelcomeHeader() {
  return (
    <header className="mx-auto flex w-full max-w-6xl items-center justify-between px-4 py-3 sm:px-6">
      <Logo />
      <Link href="/login" className={buttonVariants({ variant: "ghost" })}>
        Log in
      </Link>
    </header>
  );
}

function subscribeToConnection(listener: () => void): () => void {
  window.addEventListener("online", listener);
  window.addEventListener("offline", listener);
  return () => {
    window.removeEventListener("online", listener);
    window.removeEventListener("offline", listener);
  };
}

function OfflineNotice() {
  const isOnline = useSyncExternalStore(
    subscribeToConnection,
    () => navigator.onLine,
    () => true,
  );
  return (
    <div role="status">
      {!isOnline && (
        <p className="bg-foreground px-4 py-2 text-center text-background">
          You are offline. Twiggy continues when the connection is back.
        </p>
      )}
    </div>
  );
}
