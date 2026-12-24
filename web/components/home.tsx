"use client";

import { SignedInOnly } from "@/components/session";
import { DIETS } from "@/lib/words";

/** The chat with Genie moves in here next. */
export function Home() {
  return (
    <div className="mx-auto flex w-full max-w-2xl flex-1 flex-col gap-4 px-4 py-10">
      <SignedInOnly>
        {({ profile }) => (
          <>
            <h1 className="text-3xl font-bold">Hello, {profile.display_name}</h1>
            <p>
              You are set up for {DIETS[profile.diet].name.toLowerCase()} food in {profile.locality},{" "}
              {profile.city}. The chat with Genie opens here soon.
            </p>
          </>
        )}
      </SignedInOnly>
    </div>
  );
}
