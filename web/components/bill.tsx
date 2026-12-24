import { cn } from "@/lib/utils";
import { rupees } from "@/lib/words";

type Line = { dish_id: string; name: string; quantity: number; line_total: number };

/** What each dish costs, what an offer takes off, and what there is to pay. */
export function Bill({
  lines = [],
  subtotal,
  discount,
  total,
  code,
  className,
  ...props
}: {
  lines?: Line[];
  subtotal: number;
  discount: number;
  total: number;
  /** Of the offer that gives the discount. */
  code?: string | null;
} & React.ComponentProps<"dl">) {
  return (
    <dl className={cn("grid grid-cols-[1fr_auto] gap-x-6 gap-y-1.5", className)} {...props}>
      {lines.map(({ dish_id, name, quantity, line_total }) => (
        <Row key={dish_id} name={`${quantity} x ${name}`} amount={rupees(line_total)} />
      ))}
      {discount > 0 && (
        <>
          <Row name="Subtotal" amount={rupees(subtotal)} />
          <Row name={`Discount${code ? ` (${code})` : ""}`} amount={`−${rupees(discount)}`} />
        </>
      )}
      <Row
        name="Total"
        amount={rupees(total)}
        className="border-t border-foreground/15 pt-2 text-lg font-bold"
      />
    </dl>
  );
}

function Row({ name, amount, className }: { name: string; amount: string; className?: string }) {
  return (
    <div className={cn("col-span-2 grid grid-cols-subgrid", className)}>
      <dt className="min-w-0 wrap-anywhere">{name}</dt>
      <dd className="text-right tabular-nums">{amount}</dd>
    </div>
  );
}
