// design-system/components/LearnedItem/README.md
// One point Wi learned from a source. Tap it to cross it out; a dropped point
// never enters the twin. The points are only saved after the expert confirms.
import { CheckIcon } from "./icons";
import { cn } from "./cn";

export type LearnedState = "pending" | "kept" | "dropped";

export function LearnedItem({
  text,
  state,
  onToggle,
  disabled = false,
}: {
  text: string;
  state: LearnedState;
  onToggle?: () => void;
  disabled?: boolean;
}) {
  const dropped = state === "dropped";
  return (
    <button
      type="button"
      aria-pressed={state === "kept"}
      disabled={disabled || !onToggle}
      onClick={onToggle}
      className={cn(
        "flex w-full items-start gap-3 rounded-md p-2 text-left transition-colors",
        onToggle && !disabled && "hover:bg-tint-blue-soft",
        disabled && "cursor-default",
      )}
    >
      <span
        className={cn(
          "mt-0.5 inline-flex size-5 shrink-0 items-center justify-center rounded-full border",
          state === "kept"
            ? "border-success bg-success text-white"
            : "border-border-control bg-surface-card text-transparent",
        )}
      >
        <CheckIcon size={12} strokeWidth={3} />
      </span>
      <span className={cn("body min-w-0 flex-1", dropped ? "line-through text-text-muted" : "text-ink")}>
        {text}
      </span>
    </button>
  );
}
