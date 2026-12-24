import Link from "next/link";

/** Our own mark: a twig with two leaves. The same drawing is app/icon.svg. */
export function Logo() {
  return (
    <Link href="/" className="inline-flex min-h-11 items-center gap-2 rounded-md">
      <svg viewBox="0 0 32 32" aria-hidden className="size-8 text-primary">
        <path
          d="M16 29V13"
          fill="none"
          stroke="currentColor"
          strokeWidth="2.5"
          strokeLinecap="round"
        />
        <path d="M16 15C16 8 11 4 4 4c0 7 5 11 12 11Z" fill="currentColor" />
        <path d="M16 22c0-6 4-9 11-9 0 6-4 9-11 9Z" fill="currentColor" opacity="0.65" />
      </svg>
      <span className="font-heading text-xl font-bold tracking-tight">Twiggy</span>
    </Link>
  );
}
