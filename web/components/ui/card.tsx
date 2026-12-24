import { cn } from "@/lib/utils";

/** A named part of a page. */
export function Card({
  title,
  className,
  ...props
}: { title: string } & React.ComponentProps<"section">) {
  return (
    <section
      aria-label={title}
      className={cn("flex flex-col gap-3 rounded-xl border bg-card p-4", className)}
      {...props}
    />
  );
}
