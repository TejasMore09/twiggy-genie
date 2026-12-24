import { cn } from "@/lib/utils";

/** Shared by inputs and selects. 16 px text, because iOS zooms into anything smaller. */
export const controlStyle =
  "min-h-11 w-full min-w-0 rounded-md border border-input bg-card px-3 text-base transition-colors placeholder:text-muted-foreground disabled:opacity-60 aria-invalid:border-2 aria-invalid:border-primary";

export function Input({ className, ...props }: React.ComponentProps<"input">) {
  return <input className={cn(controlStyle, className)} {...props} />;
}

/** The browser's own select: it works with a keyboard and a phone's picker without extra code. */
export function Select({ className, ...props }: React.ComponentProps<"select">) {
  return <select className={cn(controlStyle, className)} {...props} />;
}
