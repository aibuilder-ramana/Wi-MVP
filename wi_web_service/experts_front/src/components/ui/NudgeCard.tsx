// design-system/components/NudgeCard/README.md
// One concrete reason to take the next step, told with the expert's own
// numbers: "3 people asked about cardiology this week · ₹3,600 missed".
import type { ReactNode } from "react";
import { IconTile } from "./SelectableCard";

export function NudgeCard({
  icon,
  title,
  amount,
  children,
  note,
}: {
  icon: ReactNode;
  /** What happened, in one line. */
  title: string;
  /** The number that matters, already formatted ("₹3,600"). */
  amount?: string;
  /** What it means / what to do, one or two sentences. */
  children: ReactNode;
  /** Fine print, e.g. "Demo: simulated requests". */
  note?: string;
}) {
  return (
    <section className="flex flex-col gap-3 rounded-xl border border-border-subtle bg-surface-card p-4 shadow-lift">
      <div className="flex items-center gap-3">
        <IconTile>{icon}</IconTile>
        <p className="label m-0 flex-1 text-ink">{title}</p>
      </div>
      {amount && <p className="h1 m-0 text-ink">{amount}</p>}
      <p className="body m-0 text-text-secondary">{children}</p>
      {note && <p className="caption m-0 text-text-muted">{note}</p>}
    </section>
  );
}
