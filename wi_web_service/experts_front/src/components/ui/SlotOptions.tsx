// design-system/components/SlotOptions/README.md
// The three times the twin proposes inside its message (the simulated booking): three buttons, the zone
// they are written in, and, once one is picked, the others disabled and the picked one marked.
import { CheckIcon } from "./icons";
import { cn } from "./cn";

export type SlotOptionItem = { id: string; label: string };

export function SlotOptions({
  options,
  picked = null,
  timezone,
  onPick,
  pendingId = null,
  disabled = false,
  error,
}: {
  options: SlotOptionItem[];
  /** The `id` of the picked option: all buttons are disabled and this one is marked. */
  picked?: string | null;
  /** Shown under the buttons: "Times shown in Asia/Kolkata". */
  timezone?: string | null;
  onPick: (id: string) => void;
  /** The option being sent right now: marked as picked while the answer comes. */
  pendingId?: string | null;
  /** Nobody can pick (the expert's view). */
  disabled?: boolean;
  /** A line in `warning-ink` when the pick failed. */
  error?: string;
}) {
  const chosen = picked ?? pendingId;
  const locked = disabled || chosen !== null;
  return (
    <div className="flex w-full min-w-56 flex-col gap-2">
      <div role="group" aria-label="Times" className="flex flex-col gap-2">
        {options.map((o) => {
          const isChosen = chosen === o.id;
          return (
            <button
              key={o.id}
              type="button"
              aria-pressed={isChosen}
              disabled={locked}
              onClick={() => onPick(o.id)}
              className={cn(
                "label flex min-h-touch items-center justify-center gap-2 rounded-lg px-4 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-brand-blue",
                isChosen
                  ? "border-emphasis border-brand-blue bg-tint-selected text-ink"
                  : locked
                    ? "cursor-not-allowed bg-disabled-fill text-disabled-ink"
                    : "border border-border-control bg-surface-card text-ink hover:border-brand-blue",
              )}
            >
              {isChosen && <CheckIcon size={16} strokeWidth={3} className="text-brand-blue" />}
              {o.label}
            </button>
          );
        })}
      </div>
      {error && <p className="caption m-0 font-semibold text-warning-ink">{error}</p>}
      {timezone && <p className="caption m-0 text-text-muted">Times shown in {timezone}</p>}
    </div>
  );
}
