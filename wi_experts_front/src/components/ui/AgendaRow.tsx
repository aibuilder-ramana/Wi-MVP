// design-system/components/AgendaRow/README.md
// One consultation line of the Calendar agenda: time · name · duration · price.
import { Badge } from "./Badge";
import { cn } from "./cn";

export function AgendaRow({
  time,
  name,
  duration,
  price,
  status,
  onOpen,
}: {
  /** "4:00 PM". */
  time: string;
  name: string;
  /** "30 min". */
  duration: string;
  /** Already formatted: "$90", "₹1,500". */
  price: string;
  /** "new": the expert has not opened it yet. "canceled": it was canceled. */
  status?: "new" | "canceled";
  onOpen?: () => void;
}) {
  const content = (
    <>
      <span className="label w-20 shrink-0 whitespace-nowrap tabular-nums text-ink">{time}</span>
      <span className="flex min-w-0 flex-1 flex-col gap-0.5">
        <span className="flex items-center gap-2">
          <span className={cn("label truncate", status === "canceled" ? "text-text-muted line-through" : "text-ink")}>{name}</span>
          {status === "new" && <Badge variant="new">New</Badge>}
          {status === "canceled" && <Badge variant="canceled">Canceled</Badge>}
        </span>
        <span className="caption text-text-secondary">{duration}</span>
      </span>
      <span className={cn("label shrink-0 tabular-nums", status === "canceled" ? "text-text-muted" : "text-ink")}>{price}</span>
    </>
  );

  if (!onOpen) {
    return <div className="flex min-h-touch items-center gap-3 rounded-xl border border-border-subtle bg-surface-card px-4 py-2">{content}</div>;
  }
  return (
    <button
      type="button"
      onClick={onOpen}
      className="flex min-h-touch w-full items-center gap-3 rounded-xl border border-border-subtle bg-surface-card px-4 py-2 text-left focus-visible:outline-2 focus-visible:-outline-offset-2 focus-visible:outline-brand-blue"
    >
      {content}
    </button>
  );
}
