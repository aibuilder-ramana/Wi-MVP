"use client";
// "Your calendar" (busy, open and booked blocks) and "What people see" (times only).
import { useState } from "react";
import { cn, Logo, Spinner } from "@/components/ui";
import type { Preview, PreviewDay, Span } from "@/lib/availability/api";
import { clock, DAY_SHORT, dateLabel, minuteIn, timeIn } from "@/lib/availability/format";

const HOUR = 36;
const WHY: Record<string, string> = {
  paused: "Paused", away: "Day off", off: "Not available", full: "Fully booked", busy: "Nothing free",
  closed: "Not open for booking yet",
};

export function WeekPreview({ preview, zone }: { preview: Preview | null; zone: string }) {
  const [week, setWeek] = useState(0);
  const [mine, setMine] = useState(true);
  if (!preview) {
    return <div className="flex justify-center py-10"><Spinner size={24} className="text-brand-blue" /></div>;
  }
  const days = preview.days.slice(week * 7, week * 7 + 7);
  const end = (span: Span) => minuteIn(span.ends_at, zone) || 1440;
  const marks = days.flatMap((day) => [
    ...day.busy.concat(day.booked).flatMap((s) => [minuteIn(s.starts_at, zone), end(s)]),
    ...day.slots.flatMap((s) => [minuteIn(s, zone), minuteIn(s, zone) + preview.duration_minutes]),
  ]);
  // Show at least 8 AM to 9 PM; all-day events don't stretch the grid to midnight.
  const first = Math.floor(Math.min(480, ...marks.filter((m) => m > 0)) / 60) * 60;
  const last = Math.ceil(Math.max(1260, ...marks.filter((m) => m < 1440)) / 60) * 60;
  const block = (from: number, to: number) => ({
    top: ((Math.max(from, first) - first) / 60) * HOUR,
    height: Math.max(((Math.min(to, last) - Math.max(from, first)) / 60) * HOUR - 2, 0),
  });
  const weekday = (day: PreviewDay) => DAY_SHORT[(new Date(`${day.date}T12:00:00Z`).getUTCDay() + 6) % 7];
  const count = days.reduce((n, day) => n + day.slots.length, 0);
  const tab = (on: boolean) => cn("rounded-md px-3 py-1.5 text-[13px] font-medium text-ink", on && "bg-surface-card shadow-card");

  return (
    <div className="flex flex-col gap-3">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex items-center gap-1">
          <strong className="min-w-[150px] text-[14px] text-ink">
            {dateLabel(days[0].date)} – {dateLabel(days[days.length - 1].date)}
          </strong>
          <button type="button" aria-label="Earlier week" disabled={week === 0} onClick={() => setWeek(0)}
                  className="size-8 rounded-md text-ink disabled:text-disabled-ink">‹</button>
          <button type="button" aria-label="Later week" disabled={week === 1} onClick={() => setWeek(1)}
                  className="size-8 rounded-md text-ink disabled:text-disabled-ink">›</button>
        </div>
        <div className="flex gap-1 rounded-lg bg-surface-subtle p-0.5">
          <button type="button" aria-pressed={mine} onClick={() => setMine(true)} className={tab(mine)}>Your calendar</button>
          <button type="button" aria-pressed={!mine} onClick={() => setMine(false)} className={tab(!mine)}>What people see</button>
        </div>
      </div>

      {mine ? (
        <>
          <div className="overflow-x-auto">
            <div className="grid min-w-[520px] grid-cols-[46px_repeat(7,minmax(0,1fr))]">
              <span />
              {days.map((day) => (
                <div key={day.date} className="pb-2 text-center text-[12.5px] text-ink">
                  {weekday(day)} <strong>{Number(day.date.slice(8))}</strong>
                </div>
              ))}
              <div className="relative" style={{ height: ((last - first) / 60) * HOUR }}>
                {Array.from({ length: (last - first) / 120 }, (_, i) => first + i * 120).map((m) => (
                  <span key={m} className="absolute left-0 -translate-y-1/2 text-[11px] text-text-muted"
                        style={{ top: ((m - first) / 60) * HOUR }}>{clock(m)}</span>
                ))}
              </div>
              {days.map((day) => (
                <div key={day.date} className="relative border-l border-border-subtle">
                  {day.busy.map((s) => (
                    <div key={s.starts_at} className="absolute inset-x-0.5 overflow-hidden rounded-md bg-surface-sunk px-1.5 py-1 text-[11px] text-text-secondary"
                         style={block(minuteIn(s.starts_at, zone), end(s))}>Busy</div>
                  ))}
                  {day.slots.map((s) => (
                    <div key={s} className="absolute inset-x-0.5 flex items-start gap-1 overflow-hidden rounded-md border border-success bg-success-tint px-1.5 text-[12px] font-semibold text-success-ink"
                         style={block(minuteIn(s, zone), minuteIn(s, zone) + preview.duration_minutes)}>
                      <Logo size={13} />{timeIn(s, zone).replace(/ [AP]M/, "")}
                    </div>
                  ))}
                  {day.booked.map((s) => (
                    <div key={s.starts_at} className="absolute inset-x-0.5 overflow-hidden rounded-md bg-brand-blue px-1.5 py-0.5 text-[11px] text-white"
                         style={block(minuteIn(s.starts_at, zone), end(s))}>
                      <strong className="block text-[12px]">{timeIn(s.starts_at, zone).replace(/ [AP]M/, "")}</strong>Booked
                    </div>
                  ))}
                </div>
              ))}
            </div>
          </div>
          <p className="caption m-0 border-t border-border-subtle pt-3 text-text-muted">
            {count ? `${count} ${count === 1 ? "time is" : "times are"} open this week for a ${preview.duration_minutes}-minute call, in ${zone}.` : "Nothing is open this week."}
          </p>
        </>
      ) : (
        <div>
          {days.map((day) => (
            <div key={day.date} className="flex min-h-[52px] items-center gap-4 border-t border-border-subtle py-1.5">
              <span className="label w-24 shrink-0 text-ink">{dateLabel(day.date)}</span>
              <div className="flex flex-wrap gap-2">
                {day.slots.map((s) => (
                  <span key={s} className="rounded-pill border border-border-control px-3 py-1.5 text-[13px] font-medium text-ink">{timeIn(s, zone)}</span>
                ))}
                {!day.slots.length && <span className="caption text-text-muted">{WHY[day.reason ?? "busy"]}</span>}
              </div>
            </div>
          ))}
          <p className="caption m-0 border-t border-border-subtle pt-3 text-text-muted">
            This is all anyone sees from your calendar. In the chat, times show in the visitor&apos;s own time zone.
          </p>
        </div>
      )}
    </div>
  );
}
