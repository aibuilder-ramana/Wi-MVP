"use client";
// One drifted answer of the fixed test set: what the expert approved before,
// what the twin answers now, and the two ways out. "Right" keeps the new
// answer as the approved one; "Correct it" opens the shared correction sheet
// with this run attached.
import { Button, Callout, InfoCard, Sheet } from "@/components/ui";
import type { TestRun } from "@/lib/api/twin";

export function ChangedAnswerSheet({
  run,
  onClose,
  onConfirm,
  onCorrect,
  busy,
  error,
}: {
  run: TestRun;
  onClose: () => void;
  onConfirm: () => void;
  onCorrect: () => void;
  busy: boolean;
  error: string;
}) {
  return (
    <Sheet open onClose={onClose} title="Did your twin change its answer?">
      <div className="flex flex-col gap-4">
        <h3 className="h3 m-0 text-ink">{run.question}</h3>
        <InfoCard title="Before, you approved">{run.approved_answer}</InfoCard>
        <InfoCard title="Now it answers">{run.answer}</InfoCard>
        <p className="caption m-0 text-text-secondary">
          If the new answer is right, keep it. If not, tell your twin the right answer and why.
        </p>
        {error && <Callout variant="consent">{error}</Callout>}
        <Button onClick={onConfirm} busy={busy}>Yes, the new answer is right</Button>
        <Button variant="secondary" onClick={onCorrect} disabled={busy}>No, correct it</Button>
      </div>
    </Sheet>
  );
}
