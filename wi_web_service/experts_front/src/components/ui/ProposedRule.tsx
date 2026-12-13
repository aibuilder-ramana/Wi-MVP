// design-system/components/ProposedRule/README.md
// After a correction, the general rule Wi proposes. Yes saves it; Edit opens
// the rule editor; Only for this question saves just the example.
import { Button } from "./Button";
import { TextAction } from "./TextAction";

export function ProposedRule({
  rule,
  onYes,
  onEdit,
  onOnlyThis,
  busy = false,
}: {
  rule: string;
  onYes: () => void;
  onEdit: () => void;
  onOnlyThis: () => void;
  busy?: boolean;
}) {
  return (
    <div className="flex flex-col gap-3 rounded-xl border border-border-info bg-tint-blue-soft p-4">
      <p className="body m-0 text-ink-strong-blue">
        <span className="label">So, in general:</span> {rule}
      </p>
      <Button size="compact" onClick={onYes} busy={busy}>
        Yes
      </Button>
      <div className="flex flex-wrap items-center justify-between gap-x-4 gap-y-1">
        <TextAction onClick={onEdit} disabled={busy}>Edit</TextAction>
        <TextAction onClick={onOnlyThis} disabled={busy}>Only for this question</TextAction>
      </div>
    </div>
  );
}
