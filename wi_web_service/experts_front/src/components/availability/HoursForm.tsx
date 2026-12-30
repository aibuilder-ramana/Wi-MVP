"use client";
// Days, times, daily cap, time zone and the finer settings.
import { useState } from "react";
import { cn, DayChips, TextAction, type Weekday } from "@/components/ui";
import type { Range, Settings } from "@/lib/availability/api";
import { DAY_SHORT, merge, PARTS, span } from "@/lib/availability/format";

const SELECT = "text-base h-input rounded-md border border-border-control bg-surface-card px-2 text-ink";
const TIME = "text-base h-input min-w-0 flex-1 rounded-md border border-border-control bg-surface-card px-2 text-ink";
const NOTICE: [number, string][] = [[60, "1 hour"], [120, "2 hours"], [240, "4 hours"], [720, "12 hours"], [1440, "1 day"], [2880, "2 days"]];

const toInput = (m: number) => `${String(Math.floor(Math.min(m, 1439) / 60)).padStart(2, "0")}:${String(Math.min(m, 1439) % 60).padStart(2, "0")}`;
const fromInput = (value: string) => {
  const [hour, minute] = value.split(":").map(Number);
  return Math.round((hour * 60 + minute) / 15) * 15;
};

/** The parts of the day that make up every open day's hours, or null when they are exact times. */
function partsOf(windows: Range[][]): string[] | null {
  const open = windows.filter((r) => r.length);
  if (!open.length) return [];
  for (let mask = 1; mask < 8; mask++) {
    const chosen = PARTS.filter((_, i) => mask & (1 << i));
    const want = JSON.stringify(merge(chosen.map((p) => [...p.range] as Range)));
    if (open.every((r) => JSON.stringify(r) === want)) return chosen.map((p) => p.key);
  }
  return null;
}

export function HoursForm({ settings, onChange, offerings }: {
  settings: Settings;
  onChange: (settings: Settings) => void;
  offerings: { duration_minutes: number; price: string }[];
}) {
  const [exact, setExact] = useState(false);
  const [more, setMore] = useState(false);
  const parts = partsOf(settings.windows);
  const custom = exact || parts === null;
  const set = (patch: Partial<Settings>) => onChange({ ...settings, ...patch });
  const openDays = settings.windows.flatMap((r, i) => (r.length ? [(i + 1) as Weekday] : []));
  const usual = settings.windows.find((r) => r.length) ?? [PARTS[2].range];
  const setDay = (day: number, ranges: Range[]) => set({ windows: settings.windows.map((r, i) => (i === day ? ranges : r)) });
  const zones = typeof Intl.supportedValuesOf === "function" ? Intl.supportedValuesOf("timeZone") : [];

  function togglePart(key: string) {
    const next = (parts ?? []).includes(key) ? (parts ?? []).filter((k) => k !== key) : [...(parts ?? []), key];
    if (!next.length) return;                       // close days with the day buttons, not by removing every time
    const ranges = merge(PARTS.filter((p) => next.includes(p.key)).map((p) => [...p.range] as Range));
    set({ windows: settings.windows.map((r) => (r.length ? ranges : [])) });
  }

  return (
    <div className="flex flex-col gap-5">
      <section className="flex flex-col gap-2">
        <h2 className="label m-0 text-ink">Days</h2>
        <DayChips
          value={openDays}
          onChange={(days) => set({ windows: settings.windows.map((r, i) => (days.includes((i + 1) as Weekday) ? (r.length ? r : usual) : [])) })}
        />
      </section>

      <section className="flex flex-col gap-2">
        <div className="flex items-center justify-between gap-3">
          <h2 className="label m-0 text-ink">Times</h2>
          {parts !== null && <TextAction onClick={() => setExact(!exact)}>{exact ? "Parts of the day" : "Set exact times"}</TextAction>}
        </div>
        {!custom ? (
          <div className="grid grid-cols-3 gap-2">
            {PARTS.map((part) => {
              const on = parts?.includes(part.key) ?? false;
              return (
                <button key={part.key} type="button" aria-pressed={on} onClick={() => togglePart(part.key)}
                        className={cn("min-h-[60px] rounded-md border px-1 py-2 text-[14px] font-medium",
                                      on ? "border-brand-blue bg-tint-blue-soft text-ink-strong-blue" : "border-border-control bg-surface-card text-ink")}>
                  <span className="block">{part.label}</span>
                  <span className="block text-[11.5px] font-normal whitespace-nowrap">{span(part.range)}</span>
                </button>
              );
            })}
          </div>
        ) : (
          <div className="flex flex-col gap-2">
            {settings.windows.map((ranges, day) => ranges.length > 0 && (
              <div key={DAY_SHORT[day]} className="flex flex-col gap-1">
                {ranges.map((range, n) => (
                  <div key={n} className="flex items-center gap-2">
                    <span className="caption w-9 shrink-0 text-text-secondary">{n ? "" : DAY_SHORT[day]}</span>
                    <input type="time" step={900} aria-label={`${DAY_SHORT[day]} from`} className={TIME} value={toInput(range[0])}
                           onChange={(e) => e.target.value && setDay(day, ranges.map((r, j) => (j === n ? [fromInput(e.target.value), Math.max(r[1], Math.min(fromInput(e.target.value) + 60, 1440))] : r)))} />
                    <span className="caption text-text-muted">to</span>
                    <input type="time" step={900} aria-label={`${DAY_SHORT[day]} to`} className={TIME} value={toInput(range[1])}
                           onChange={(e) => e.target.value && setDay(day, ranges.map((r, j) => (j === n && fromInput(e.target.value) > r[0] ? [r[0], fromInput(e.target.value)] : r)))} />
                    {n > 0
                      ? <button type="button" aria-label={`Remove ${DAY_SHORT[day]} range`} className="size-8 text-text-muted" onClick={() => setDay(day, ranges.filter((_, j) => j !== n))}>×</button>
                      : <button type="button" aria-label={`Add ${DAY_SHORT[day]} range`} className="size-8 text-text-muted disabled:opacity-30" disabled={ranges.length >= 4 || ranges[ranges.length - 1][1] >= 1380}
                                onClick={() => { const from = ranges[ranges.length - 1][1]; setDay(day, [...ranges, [Math.min(from + 60, 1380), Math.min(from + 120, 1440)]]); }}>+</button>}
                  </div>
                ))}
              </div>
            ))}
          </div>
        )}
      </section>

      <section className="flex flex-col gap-2">
        <h2 className="label m-0 text-ink">Most calls in a day</h2>
        <div className="grid grid-cols-[repeat(4,minmax(0,1fr))_minmax(0,1.7fr)] gap-1.5">
          {[1, 2, 3, 5, null].map((n) => (
            <button key={n ?? "none"} type="button" aria-pressed={settings.max_per_day === n} onClick={() => set({ max_per_day: n })}
                    className={cn("h-11 rounded-md border text-[14px] font-medium",
                                  settings.max_per_day === n ? "border-brand-blue bg-tint-blue-soft text-ink-strong-blue" : "border-border-control bg-surface-card text-ink")}>
              {n ?? "No limit"}
            </button>
          ))}
        </div>
      </section>

      <section className="flex flex-col gap-3 border-t border-border-subtle pt-4">
        <div className="flex justify-between gap-3 text-[14px]">
          <span className="text-text-secondary">Call length and price</span>
          <span className="text-right text-ink">{offerings.map((o) => `${o.duration_minutes} min · ${o.price}`).join(", ") || "Not set"}</span>
        </div>
        <label className="flex items-center justify-between gap-3 text-[14px] text-text-secondary">Time zone
          <select className={cn(SELECT, "max-w-[220px]")} value={settings.timezone} onChange={(e) => set({ timezone: e.target.value })}>
            {(zones.includes(settings.timezone) ? zones : [settings.timezone, ...zones]).map((z) => <option key={z} value={z}>{z.replaceAll("_", " ")}</option>)}
          </select>
        </label>
        <button type="button" aria-expanded={more} onClick={() => setMore(!more)} className="min-h-9 text-left text-[14px] font-medium text-ink">
          Notice, gaps and booking window {more ? "▴" : "▾"}
        </button>
        {more && (
          <div className="flex flex-col gap-3 text-[14px] text-text-secondary">
            <label className="flex items-center justify-between gap-3">Gap between calls
              <select className={SELECT} value={settings.gap_minutes} onChange={(e) => set({ gap_minutes: Number(e.target.value) })}>
                {[0, 10, 15, 30, 60].map((n) => <option key={n} value={n}>{n === 0 ? "None" : n === 60 ? "1 hour" : `${n} minutes`}</option>)}
              </select>
            </label>
            <label className="flex items-center justify-between gap-3">Shortest notice
              <select className={SELECT} value={settings.min_notice_minutes} onChange={(e) => set({ min_notice_minutes: Number(e.target.value) })}>
                {NOTICE.map(([value, label]) => <option key={value} value={value}>{label}</option>)}
              </select>
            </label>
            <label className="flex items-center justify-between gap-3">Book up to
              <select className={SELECT} value={settings.horizon_days} onChange={(e) => set({ horizon_days: Number(e.target.value) })}>
                <option value={7}>1 week ahead</option><option value={14}>2 weeks ahead</option><option value={30}>1 month ahead</option>
              </select>
            </label>
          </div>
        )}
      </section>
    </div>
  );
}
