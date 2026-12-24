import { Home } from "@/components/home";
import { Landing } from "@/components/landing";
import { Confetti } from "@/components/new-year";
import { BySession } from "@/components/session";

export default function HomePage() {
  return (
    <>
      <Confetti />
      <BySession signedIn={<Home />} signedOut={<Landing />} />
    </>
  );
}
