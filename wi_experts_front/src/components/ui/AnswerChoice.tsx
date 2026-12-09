// design-system/components/AnswerChoice/README.md
// One candidate answer in the training: where it comes from, the text, and the
// two taps that mark it correct or incorrect; once correct, it can be chosen
// as the one that sounds like the expert.
import { CheckIcon, CloseIcon } from "./icons";
import { GroundingNote, type Grounding } from "./GroundingNote";
import { TextAction } from "./TextAction";
import { cn } from "./cn";

export type AnswerChoiceState = "default" | "correct" | "incorrect" | "best";

export function AnswerChoice({
  text,
  grounding,
  state = "default",
  onCorrect,
  onIncorrect,
  onBest,
  disabled = false,
}: {
  text: string;
  grounding: Grounding;
  state?: AnswerChoiceState;
  onCorrect?: () => void;
  onIncorrect?: () => void;
  /** Only shown once the answer is marked correct. */
  onBest?: () => void;
  disabled?: boolean;
}) {
  const isCorrect = state === "correct" || state === "best";
  const isIncorrect = state === "incorrect";
  const iconButton = "inline-flex min-h-touch min-w-touch items-center justify-center rounded-full border";
  return (
    <div
      className={cn(
        "flex w-full flex-col gap-2.5 rounded-xl p-3.5",
        state === "best" && "border-emphasis border-brand-blue bg-tint-selected",
        state === "correct" && "border border-success-border bg-success-tint",
        state === "incorrect" && "border border-danger bg-surface-card",
        state === "default" && "border border-border-subtle bg-surface-card",
      )}
    >
      <GroundingNote grounding={grounding} />
      <p className="body m-0 whitespace-pre-wrap text-ink">{text}</p>
      <div className="flex flex-wrap items-center gap-2">
        <button
          type="button"
          aria-label="Mark as correct"
          aria-pressed={isCorrect}
          disabled={disabled || isCorrect}
          onClick={onCorrect}
          className={cn(
            iconButton,
            isCorrect ? "border-success bg-success text-white" : "border-border-control bg-surface-card text-text-muted",
          )}
        >
          <CheckIcon size={18} strokeWidth={3} />
        </button>
        <button
          type="button"
          aria-label="Mark as incorrect"
          aria-pressed={isIncorrect}
          disabled={disabled || isIncorrect}
          onClick={onIncorrect}
          className={cn(
            iconButton,
            isIncorrect ? "border-danger bg-danger text-white" : "border-border-control bg-surface-card text-text-muted",
          )}
        >
          <CloseIcon size={18} strokeWidth={3} />
        </button>
        {isCorrect && (
          <span className="ml-auto">
            {state === "best" ? (
              <span className="caption font-semibold text-brand-blue">This one sounds like me</span>
            ) : onBest ? (
              <TextAction onClick={onBest} disabled={disabled}>This one sounds like me</TextAction>
            ) : null}
          </span>
        )}
      </div>
    </div>
  );
}
