// design-system/components/TimeRangeField/README.md
// The hours of one availability range: from / to, in 30-minute steps.
import { ChevronDownIcon } from "./icons";

const formatMinute = (minute: number) => {
  if (minute >= 1440) return "Midnight";
  const hour = Math.floor(minute / 60);
  const rest = minute % 60;
  const date = new Date(Date.UTC(2000, 0, 1, hour, rest));
  return new Intl.DateTimeFormat("en-US", { hour: "numeric", minute: "2-digit", timeZone: "UTC" }).format(date);
};

const OPTIONS = Array.from({ length: 48 }, (_, i) => i * 30);

export function TimeRangeField({
  startMinute,
  endMinute,
  onChange,
  label = "Hours",
}: {
  /** Minutes from midnight, multiple of 30. */
  startMinute: number;
  /** Minutes from midnight, multiple of 30; 1440 is midnight (the end of the day). */
  endMinute: number;
  onChange: (startMinute: number, endMinute: number) => void;
  /** Accessible name of the group. */
  label?: string;
}) {
  const starts = OPTIONS.filter((minute) => minute < endMinute);
  const ends = [...OPTIONS.filter((minute) => minute > startMinute), 1440].sort((a, b) => a - b);
  const selectClass =
    "text-base h-input w-full appearance-none rounded-md border border-border-control bg-surface-card px-3 pr-9 text-ink focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-brand-blue";
  return (
    <div role="group" aria-label={label} className="flex items-end gap-2">
      <label className="flex min-w-0 flex-1 flex-col gap-2">
        <span className="caption text-text-secondary">From</span>
        <span className="relative">
          <select
            value={startMinute}
            onChange={(e) => onChange(Number(e.target.value), endMinute)}
            className={selectClass}
          >
            {starts.map((minute) => (
              <option key={minute} value={minute}>
                {formatMinute(minute)}
              </option>
            ))}
          </select>
          <ChevronDownIcon aria-hidden="true" className="pointer-events-none absolute top-1/2 right-3 -translate-y-1/2 text-text-muted" />
        </span>
      </label>
      <span className="caption pb-3 text-text-secondary">to</span>
      <label className="flex min-w-0 flex-1 flex-col gap-2">
        <span className="caption text-text-secondary">To</span>
        <span className="relative">
          <select
            value={endMinute}
            onChange={(e) => onChange(startMinute, Number(e.target.value))}
            className={selectClass}
          >
            {ends.map((minute) => (
              <option key={minute} value={minute}>
                {formatMinute(minute)}
              </option>
            ))}
          </select>
          <ChevronDownIcon aria-hidden="true" className="pointer-events-none absolute top-1/2 right-3 -translate-y-1/2 text-text-muted" />
        </span>
      </label>
    </div>
  );
}
