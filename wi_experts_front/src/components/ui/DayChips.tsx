// design-system/components/DayChips/README.md
// Mon…Sun, the days the expert takes consultations. Multi-select; selected in blue.
import { cn } from "./cn";

export type Weekday = 1 | 2 | 3 | 4 | 5 | 6 | 7;

const DAYS: Array<{ value: Weekday; label: string }> = [
  { value: 1, label: "Mon" },
  { value: 2, label: "Tue" },
  { value: 3, label: "Wed" },
  { value: 4, label: "Thu" },
  { value: 5, label: "Fri" },
  { value: 6, label: "Sat" },
  { value: 7, label: "Sun" },
];

export function DayChips({
  value,
  onChange,
  label = "Days",
}: {
  /** Selected weekdays, Monday = 1 … Sunday = 7. */
  value: Weekday[];
  onChange: (value: Weekday[]) => void;
  /** Accessible name of the group. */
  label?: string;
}) {
  const toggle = (day: Weekday) => {
    const next = value.includes(day) ? value.filter((d) => d !== day) : [...value, day];
    onChange(next.sort((a, b) => a - b));
  };
  return (
    <div role="group" aria-label={label} className="grid grid-cols-7 gap-1">
      {DAYS.map((day) => {
        const selected = value.includes(day.value);
        return (
          <button
            key={day.value}
            type="button"
            aria-pressed={selected}
            onClick={() => toggle(day.value)}
            className={cn(
              "label min-h-touch rounded-md px-1 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-brand-blue",
              selected
                ? "bg-brand-blue text-white"
                : "border border-border-control bg-surface-card text-ink hover:border-brand-blue",
            )}
          >
            {day.label}
          </button>
        );
      })}
    </div>
  );
}
