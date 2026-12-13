// design-system/components/Switch/README.md
// An on/off toggle with a visible label. role="switch", 44px touch target.
import { cn } from "./cn";

export function Switch({
  checked,
  onChange,
  label,
  hideLabel = false,
  disabled = false,
  className,
}: {
  checked: boolean;
  onChange: (checked: boolean) => void;
  /** What it switches: "AI twin answers in all my chats". Always required (it is the accessible name). */
  label: string;
  /** Keep the label for screen readers only (when the context already says it). */
  hideLabel?: boolean;
  disabled?: boolean;
  className?: string;
}) {
  return (
    <button
      type="button"
      role="switch"
      aria-checked={checked}
      disabled={disabled}
      onClick={() => onChange(!checked)}
      className={cn(
        "flex min-h-touch items-center gap-3 text-left text-ink focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-brand-blue disabled:cursor-not-allowed disabled:opacity-50",
        !hideLabel && "w-full justify-between",
        className,
      )}
    >
      <span className={cn("label", hideLabel && "sr-only")}>{label}</span>
      <span
        aria-hidden="true"
        className={cn(
          "inline-flex h-7 w-12 shrink-0 items-center rounded-pill p-0.5 transition-colors",
          checked ? "bg-brand-blue" : "bg-switch-off",
        )}
      >
        <span
          className={cn(
            "size-6 rounded-full bg-surface-card shadow-footer transition-transform",
            checked ? "translate-x-5" : "translate-x-0",
          )}
        />
      </span>
    </button>
  );
}
