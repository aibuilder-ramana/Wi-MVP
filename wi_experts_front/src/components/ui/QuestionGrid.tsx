// design-system/components/QuestionGrid/README.md
// The 2×2 quadrant of questions the twin proposes to train on. Each one is a
// whole tap target; the text is capped at three lines.
import { cn } from "./cn";

export type TrainingQuestion = { id: string; text: string };

export function QuestionGrid({
  questions,
  selectedId,
  onPick,
  disabled = false,
  label = "Questions to train your twin",
}: {
  questions: TrainingQuestion[];
  selectedId?: string | null;
  onPick: (id: string) => void;
  disabled?: boolean;
  /** Accessible name of the group. */
  label?: string;
}) {
  return (
    <div role="group" aria-label={label} className="grid grid-cols-2 gap-2">
      {questions.map((question) => {
        const selected = question.id === selectedId;
        return (
          <button
            key={question.id}
            type="button"
            aria-pressed={selected}
            disabled={disabled}
            onClick={() => onPick(question.id)}
            className={cn(
              "min-h-32 rounded-md p-3.5 text-left body",
              selected
                ? "border-emphasis border-brand-blue bg-tint-selected text-ink"
                : "border border-border-control bg-surface-card text-ink",
              disabled && "cursor-not-allowed border-transparent bg-disabled-fill text-disabled-ink",
            )}
          >
            <span className="line-clamp-3">{question.text}</span>
          </button>
        );
      })}
    </div>
  );
}
