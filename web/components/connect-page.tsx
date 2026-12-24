"use client";

import { ChevronLeft } from "lucide-react";
import Link from "next/link";
import { useState } from "react";

import { AccessKeys } from "@/components/access-keys";
import { CopyButton } from "@/components/copy-button";
import { BySession, SignedInOnly } from "@/components/session";
import { buttonVariants } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import type { NewAccessKey } from "@/lib/api";
import { CURSOR_FILE, cursorConfig } from "@/lib/connect";
import { withNext } from "@/lib/paths";

const PATH = "/account/connect";

/** The guide is for everyone. Creating a key needs an account. */
export function ConnectPage({ mcpUrl }: { mcpUrl: string }) {
  const [fresh, setFresh] = useState<NewAccessKey | null>(null);
  return (
    <>
      <BySession
        signedIn={
          <Link
            href="/account"
            className="-ml-1 flex min-h-11 items-center gap-1 self-start rounded-md pr-2 font-medium text-primary"
          >
            <ChevronLeft aria-hidden className="size-5" />
            Account
          </Link>
        }
        signedOut={null}
      />
      <div className="flex flex-col gap-2">
        <h1 className="text-3xl font-bold">Use Twiggy in your assistant</h1>
        <p className="text-muted-foreground">
          Order from Claude, with the same cart, prices and food rules as here.
        </p>
      </div>
      <BySession
        // The keys wait until the account is known. Before that the API would refuse to list them.
        signedIn={
          <SignedInOnly>{() => <AccessKeys fresh={fresh} onCreated={setFresh} />}</SignedInOnly>
        }
        signedOut={<LogInFirst />}
      />
      <Claude mcpUrl={mcpUrl} />
      <Cursor config={cursorConfig(mcpUrl, fresh?.token)} />
      <Card title="ChatGPT">
        <h2 className="text-xl font-bold">ChatGPT: not yet</h2>
        <p>
          ChatGPT connects only to services with an OAuth login or with no login at all. Twiggy uses
          a key, so it does not work there yet.
        </p>
      </Card>
    </>
  );
}

function LogInFirst() {
  return (
    <Card title="Access keys" className="items-start gap-4">
      <h2 className="text-xl font-bold">1. Create an access key</h2>
      <p>The key tells Twiggy whose cart and food rules to use, so you need an account first.</p>
      <div className="flex flex-wrap gap-2">
        <Link href={withNext("/signup", PATH)} className={buttonVariants()}>
          Create an account
        </Link>
        <Link href={withNext("/login", PATH)} className={buttonVariants({ variant: "outline" })}>
          Log in
        </Link>
      </div>
    </Card>
  );
}

const STEPS = "flex list-decimal flex-col gap-3 pl-6 marker:font-semibold";
const CODE = "rounded bg-muted px-1.5 py-0.5 text-sm wrap-anywhere";

function Claude({ mcpUrl }: { mcpUrl: string }) {
  return (
    <Card title="Claude" className="gap-4">
      <h2 className="text-xl font-bold">2. Add it to Claude</h2>
      <ol className={STEPS}>
        <li>
          In Claude, open <b>Customize</b>, then <b>Connectors</b>. Choose <b>Add</b>, then{" "}
          <b>Add custom connector</b>.
        </li>
        <li>
          Paste this address and continue:
          <div className="flex flex-col gap-2 pt-2">
            <code className="rounded-md bg-muted p-3 text-sm wrap-anywhere select-all">
              {mcpUrl}
            </code>
            <CopyButton text={mcpUrl} label="Copy the address" />
          </div>
        </li>
        <li>
          As the sign-in method choose <b>API key</b>. Paste your access key, and send it as{" "}
          <b>Authorization: Bearer</b>.
        </li>
        <li>
          Choose <b>Add</b>. In a chat, switch Twiggy on under <b>+</b> and <b>Connectors</b>, and
          ask for something to eat.
        </li>
      </ol>
      <p className="text-sm text-muted-foreground">
        The first answer can take a minute while our free server wakes up.
      </p>
    </Card>
  );
}

function Cursor({ config }: { config: string }) {
  return (
    <Card title="Cursor" className="gap-4">
      <h2 className="text-xl font-bold">Or add it to Cursor (untested)</h2>
      <p>
        These steps follow Cursor’s documentation, but we have not tried them in the app. Newer
        versions may look different. Claude is the assistant we have tested.
      </p>
      <ol className={STEPS}>
        <li>
          Open this file in a text editor, or create it:
          <ul className="flex flex-col gap-1 pt-2">
            <li>
              Windows: <code className={CODE}>{CURSOR_FILE.windows}</code>
            </li>
            <li>
              Mac and Linux: <code className={CODE}>{CURSOR_FILE.others}</code>
            </li>
          </ul>
        </li>
        <li>
          Put the settings below into it. If the file has other servers already, add only the{" "}
          <code className={CODE}>twiggy</code> part.
        </li>
        <li>
          Save it. In Notepad, set <b>Save as type</b> to <b>All files</b>, or it becomes{" "}
          <code className={CODE}>mcp.json.txt</code> and is not found.
        </li>
      </ol>
      {/* It can be scrolled sideways, so a keyboard has to reach it. */}
      <pre
        tabIndex={0}
        aria-label="Settings for Cursor"
        className="overflow-x-auto rounded-md bg-muted p-3 text-sm"
      >
        {config}
      </pre>
      <CopyButton key={config} text={config} label="Copy the settings" />
      <p className="text-sm text-muted-foreground">
        Your key is in this file, so do not put it into a project that you share.
      </p>
    </Card>
  );
}
