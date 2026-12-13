// design-system/components/ChangeNotice/README.md
// One thing that changed and needs the expert's eyes ("Your twin now answers
// something differently. Check it."): a raised card with a sparkle, the
// change, and one quiet action. It goes away once the expert confirms or
// corrects it.
import type { ReactNode } from "react";
import { SparkleIcon } from "./icons";
import { IconTile } from "./SelectableCard";
import { TextAction } from "./TextAction";

export function ChangeNotice({
  title,
  children,
  action,
  onAction,
  disabled = false,
}: {
  /** What changed, in one line. */
  title: string;
  /** The detail: the question that now gets a different answer. */
  children: ReactNode;
  /** The quiet action label ("Check it"). */
  action: string;
  onAction: () => void;
  disabled?: boolean;
}) {
  return (
    <section className="flex items-start gap-3 rounded-xl border border-border-subtle bg-surface-card p-4 shadow-lift">
      <IconTile>
        <SparkleIcon />
      </IconTile>
      <div className="flex min-w-0 flex-1 flex-col gap-1">
        <p className="label m-0 text-ink">{title}</p>
        <p className="body m-0 text-text-secondary">{children}</p>
        <TextAction onClick={onAction} disabled={disabled} className="self-start">
          {action}
        </TextAction>
      </div>
    </section>
  );
}
