import type { Metadata } from "next";

import { ConnectPage } from "@/components/connect-page";
import { backendUrl } from "@/lib/backend";

export const metadata: Metadata = { title: "Use Twiggy in your assistant" };

export default function Page() {
  return (
    <div className="mx-auto flex w-full max-w-2xl flex-1 flex-col gap-6 px-4 pt-6 pb-10">
      {/* Assistants connect to the API itself and not through this site. */}
      <ConnectPage mcpUrl={`${backendUrl()}/mcp`} />
    </div>
  );
}
