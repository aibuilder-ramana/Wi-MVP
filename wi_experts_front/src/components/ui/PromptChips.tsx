// design-system/components/PromptChips/README.md
// Tappable challenge triggers for when the blank page is the problem. Tapping
// one fills the question, it does not send it.
import { cn } from "./cn";

export function PromptChips({
  prompts,
  onPick,
  disabled = false,
  label = "Prompt ideas",
}: {
  prompts: string[];
  onPick: (prompt: string) => void;
  disabled?: boolean;
  /** Accessible name of the group. */
  label?: string;
}) {
  return (
    <div role="group" aria-label={label} className="flex flex-wrap gap-2">
      {prompts.map((prompt) => (
        <button
          key={prompt}
          type="button"
          disabled={disabled}
          onClick={() => onPick(prompt)}
          className={cn(
            "max-w-full rounded-pill border border-dashed border-border-dashed bg-surface-card px-3.5 py-2 text-left label text-brand-blue",
            disabled && "cursor-not-allowed border-transparent bg-disabled-fill text-disabled-ink",
          )}
        >
          {prompt}
        </button>
      ))}
    </div>
  );
}
