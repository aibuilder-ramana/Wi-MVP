// design-system/components/WeekStrip/README.md
// The week of Calendar: Monday to Sunday, a dot on the days with consultations,
// today marked, and arrows for the previous and next week.
import { ChevronLeftIcon, ChevronRightIcon } from "./icons";
import { cn } from "./cn";

export type WeekStripDay = {
  /** ISO date (YYYY-MM-DD); the React key and what `onSelect` returns. */
  date: string;
  /** "M", "T", "W", "T", "F", "S", "S". */
  weekday: string;
  /** 8, 9, 10… */
  day: number;
  /** The reader's today. */
  today?: boolean;
  /** At least one booked consultation that day: a blue dot. */
  hasConsultations?: boolean;
};

export function WeekStrip({
  days,
  selected,
  onSelect,
  onPrev,
  onNext,
  prevLabel = "Previous week",
  nextLabel = "Next week",
}: {
  days: WeekStripDay[];
  /** The date the agenda is showing. */
  selected: string;
  onSelect: (date: string) => void;
  onPrev: () => void;
  onNext: () => void;
  prevLabel?: string;
  nextLabel?: string;
}) {
  return (
    <div className="flex items-center gap-1 rounded-xl border border-border-subtle bg-surface-card p-1">
      <button
        type="button"
        aria-label={prevLabel}
        onClick={onPrev}
        className="inline-flex min-h-touch min-w-touch shrink-0 items-center justify-center rounded-full text-ink hover:bg-tint-blue focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-brand-blue"
      >
        <ChevronLeftIcon />
      </button>
      <div className="grid min-w-0 flex-1 grid-cols-7 gap-0.5">
        {days.map((d) => {
          const isSelected = d.date === selected;
          return (
            <button
              key={d.date}
              type="button"
              aria-pressed={isSelected}
              aria-current={d.today ? "date" : undefined}
              onClick={() => onSelect(d.date)}
              className={cn(
                "flex min-h-touch flex-col items-center justify-center gap-0.5 rounded-md px-0.5 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-brand-blue",
                isSelected
                  ? "border-emphasis border-brand-blue bg-tint-selected text-ink"
                  : "border border-transparent text-text-secondary hover:bg-tint-selected",
              )}
            >
              <span className="caption">{d.weekday}</span>
              <span className={cn("label tabular-nums", d.today && !isSelected && "text-brand-blue")}>{d.day}</span>
              <span
                aria-hidden="true"
                className={cn("size-1 rounded-full", d.hasConsultations ? "bg-brand-blue" : "bg-transparent")}
              />
            </button>
          );
        })}
      </div>
      <button
        type="button"
        aria-label={nextLabel}
        onClick={onNext}
        className="inline-flex min-h-touch min-w-touch shrink-0 items-center justify-center rounded-full text-ink hover:bg-tint-blue focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-brand-blue"
      >
        <ChevronRightIcon />
      </button>
    </div>
  );
}
