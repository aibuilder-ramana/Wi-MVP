// design-system/components/ToTeachRow/README.md
// One thing the twin got wrong or has to review, on top of the Twin tab:
// the sentence and one action (Teach, Review or Check).
import { TextAction } from "./TextAction";

export function ToTeachRow({
  text,
  actionLabel,
  onAction,
}: {
  /** The full sentence: "Kevin asked: "…". Your twin couldn't answer." */
  text: string;
  /** "Teach", "Review" or "Check". */
  actionLabel: string;
  onAction: () => void;
}) {
  return (
    <div className="flex items-center gap-3 rounded-xl border border-border-subtle bg-surface-card p-3.5">
      <p className="body m-0 min-w-0 flex-1 text-ink">{text}</p>
      <TextAction onClick={onAction}>{actionLabel}</TextAction>
    </div>
  );
}
