import Link from "next/link";

import { DemoLogins } from "@/components/demo-logins";
import { GenieAvatar } from "@/components/logo";
import { NewYearBanner } from "@/components/new-year";
import { buttonVariants } from "@/components/ui/button";

const PROMISES: { title: string; text: string; link?: { href: string; name: string } }[] = [
  {
    title: "Your food rules always count",
    text: "Vegetarian, Jain, allergic to peanuts: a dish that breaks your rules never gets into the cart.",
  },
  {
    title: "Nothing is ordered without your yes",
    text: "You see the dishes, the total and the delivery time first. Above ₹2,000 or your budget, Genie asks twice.",
  },
  {
    title: "It works in your assistant too",
    text: "Order from Claude. The cart, the prices and your rules stay the same.",
    link: { href: "/account/connect", name: "Use it from Claude" },
  },
];

export function Landing() {
  return (
    <div className="mx-auto flex w-full max-w-6xl flex-1 flex-col gap-16 px-4 pt-8 pb-10 sm:px-6 lg:pt-16">
      <NewYearBanner />
      <div className="grid items-center gap-10 lg:grid-cols-[1.1fr_1fr] lg:gap-16">
        <div className="flex flex-col items-start gap-6">
          <GenieAvatar className="size-16 sm:size-20" />
          <h1 className="text-4xl leading-[1.05] font-bold tracking-tight sm:text-6xl">
            Tell Genie what you feel like eating
          </h1>
          <p className="max-w-md text-lg text-muted-foreground">
            It finds the dish, checks it against your diet and allergies, and orders once you say
            yes.
          </p>
          <div className="flex flex-wrap gap-3">
            <Link href="/signup" className={buttonVariants()}>
              Create an account
            </Link>
            <Link href="/login" className={buttonVariants({ variant: "outline" })}>
              Log in
            </Link>
          </div>
          <DemoLogins />
        </div>
        <ExampleChat />
      </div>
      <ul className="grid gap-8 border-t pt-10 md:grid-cols-3">
        {PROMISES.map(({ title, text, link }) => (
          <li key={title} className="flex flex-col gap-2">
            <h2 className="text-xl font-bold">{title}</h2>
            <p className="text-muted-foreground">{text}</p>
            {link && (
              <Link
                href={link.href}
                className="inline-flex min-h-11 items-center self-start font-medium text-primary underline underline-offset-4"
              >
                {link.name}
              </Link>
            )}
          </li>
        ))}
      </ul>
      <footer className="mt-auto text-sm text-muted-foreground">
        Twiggy is a demo. The restaurants and dishes are sample data, and nothing is really paid or
        delivered.
      </footer>
    </div>
  );
}

/** A request from the evals, with the answer that Genie gives to it, shortened. */
function ExampleChat() {
  return (
    <figure className="flex flex-col gap-3 rounded-xl border bg-card p-4 sm:p-6">
      <figcaption className="text-sm text-muted-foreground">An example</figcaption>
      <p className="max-w-[85%] self-end rounded-lg rounded-br-sm bg-primary px-4 py-3 text-primary-foreground">
        Something spicy under 300 that arrives in 30 minutes. No peanuts, I am vegetarian.
      </p>
      <div className="flex items-end gap-2">
        <GenieAvatar />
        <div className="flex min-w-0 flex-col gap-3 rounded-lg rounded-bl-sm bg-muted px-4 py-3">
          <p>
            I picked this from Sweet Corner 85. That’s 1 x Mysore Masala Dosa (Regular) for ₹272.
            Shall I place this order?
          </p>
          <dl className="grid grid-cols-[1fr_auto] gap-x-6 gap-y-1 border-t border-foreground/15 pt-3">
            <dt>1 x Mysore Masala Dosa (Regular)</dt>
            <dd className="text-right">₹272</dd>
            <dt className="text-muted-foreground">Delivery</dt>
            <dd className="text-right">18 min</dd>
          </dl>
        </div>
      </div>
      <p className="self-end rounded-lg rounded-br-sm bg-primary px-4 py-3 text-primary-foreground">
        Yes
      </p>
    </figure>
  );
}
