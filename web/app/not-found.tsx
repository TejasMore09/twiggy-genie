import Link from "next/link";

import { GenieAvatar } from "@/components/logo";
import { buttonVariants } from "@/components/ui/button";

export default function NotFound() {
  return (
    <div className="mx-auto flex w-full max-w-xl flex-1 flex-col items-start justify-center gap-4 px-4 py-16">
      <GenieAvatar className="size-16" />
      <h1 className="text-3xl font-bold">This page is not on the menu</h1>
      <p>The link may be old, or it has a typing mistake.</p>
      <Link href="/" className={buttonVariants()}>
        Go to the home page
      </Link>
    </div>
  );
}
