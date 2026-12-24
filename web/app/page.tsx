import { Home } from "@/components/home";
import { Landing } from "@/components/landing";
import { BySession } from "@/components/session";

export default function HomePage() {
  return <BySession signedIn={<Home />} signedOut={<Landing />} />;
}
