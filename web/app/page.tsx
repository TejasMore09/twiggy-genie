import { BackendStatus } from "@/components/backend-status";
import { StreamCheck } from "@/components/stream-check";

export default function Home() {
  return (
    <main className="mx-auto flex w-full max-w-xl flex-1 flex-col justify-center gap-8 px-6 py-16">
      <header className="flex flex-col gap-2">
        <h1 className="text-3xl font-semibold tracking-tight">Twiggy Genie</h1>
        <p>Order food by asking for it. We are still building this.</p>
      </header>
      <BackendStatus />
      <StreamCheck />
    </main>
  );
}
