// design-system/components/Chip/README.md
import { CloseIcon, PlusIcon } from "./icons";
import { cn } from "./cn";

type Option<T extends string> = { value: T; label: string };

/** Choice chips: one (or many) of 2–5 options, in an equal-width grid. */
export function ChoiceChips<T extends string>({
  options,
  value,
  onChange,
  label,
}: {
  options: Option<T>[];
  value: T | null;
  onChange: (value: T) => void;
  /** Accessible name of the group. */
  label: string;
}) {
  return (
    <div
      role="radiogroup"
      aria-label={label}
      className="grid gap-2"
      style={{ gridTemplateColumns: `repeat(${options.length}, minmax(0, 1fr))` }}
    >
      {options.map((o) => {
        const selected = o.value === value;
        return (
          <button
            key={o.value}
            type="button"
            role="radio"
            aria-checked={selected}
            onClick={() => onChange(o.value)}
            className={cn(
              "link-text h-11 rounded-md px-2",
              selected
                ? "bg-brand-blue text-white"
                : "border border-border-control bg-surface-card text-ink",
            )}
          >
            {o.label}
          </button>
        );
      })}
    </div>
  );
}

/** Value chip (skills, industries) with an × to remove. */
export function ValueChip({ label, onRemove }: { label: string; onRemove?: () => void }) {
  return (
    <span className="inline-flex items-center gap-0.5 rounded-pill bg-tint-blue label pl-3.5 pr-1 text-text-chip">
      {label}
      {onRemove ? (
        <button
          type="button"
          onClick={onRemove}
          aria-label={`Remove ${label}`}
          className="inline-flex size-7.5 items-center justify-center rounded-full text-text-chip"
        >
          <CloseIcon size={14} />
        </button>
      ) : (
        <span className="w-2.5" />
      )}
    </span>
  );
}

/** Dashed "Add" pill. */
export function AddChip({ label, onClick }: { label: string; onClick: () => void }) {
  return (
    <button
      type="button"
      onClick={onClick}
      className="inline-flex h-9 items-center gap-1 rounded-pill border border-dashed border-border-dashed label bg-surface-card px-3.5 text-brand-blue"
    >
      <PlusIcon size={16} />
      {label}
    </button>
  );
}
