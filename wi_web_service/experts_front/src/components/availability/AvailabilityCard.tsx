"use client";
// "Your availability" on the profile: the next open times, the next call and
// "Something changed?". Renders nothing for an expert without the new screen.
import Link from "next/link";
import { useCallback, useEffect, useState } from "react";
import { TextAction } from "@/components/ui";
import { getCalendar } from "@/lib/api/calendar";
import { getPreview, getSetup, setPaused, type Preview, type Proposal, type Setup } from "@/lib/availability/api";
import { dateLabel, hourRows, limitText, timeIn, whenLabel } from "@/lib/availability/format";
import { changeFor, type Change } from "./actions";
import { ConfirmChange } from "./ConfirmChange";
import { TellWi } from "./TellWi";

const CHIPS = ["I'm away next week", "Open Saturday, 9 to 12", "One call a day from now on", "Pause bookings"];

export function AvailabilityCard() {
  const [setup, setSetup] = useState<Setup | null>(null);
  const [preview, setPreview] = useState<Preview | null>(null);
  const [next, setNext] = useState<string | null>(null);
  const [change, setChange] = useState<{ n: number; change: Change } | null>(null);
  const [lost, setLost] = useState("");

  const load = useCallback(async () => {
    try {
      const found = await getSetup();
      setSetup(found);
      if (!found.saved) return;
      const [times, calendar] = await Promise.all([getPreview(found.settings), getCalendar()]);
      setPreview(times);
      setNext(calendar.next?.starts_at ?? null);
    } catch {
      setSetup(null);
    }
  }, []);

  // eslint-disable-next-line react-hooks/set-state-in-effect -- the first load
  useEffect(() => { void load(); }, [load]);

  if (!setup) return null;
  const zone = setup.settings.timezone;
  const openDays = preview?.days.filter((day) => day.slots.length).slice(0, 3) ?? [];

  function proposed(proposal: Proposal) {
    const made = changeFor(proposal, setup!.settings);
    setLost(made ? proposal.note : proposal.note || "I'm not sure what to change. Try naming a day, a time or a number of calls.");
    setChange(made ? { n: Date.now(), change: made } : null);
  }

  return (
    <section className="flex flex-col gap-3 rounded-2xl border border-border-subtle bg-surface-card p-5">
      <div className="flex items-center justify-between gap-3">
        <h2 className="m-0 text-[15px] font-semibold text-ink">Your availability</h2>
        <Link href="/calendar/availability" className="text-[14px] font-medium text-text-secondary no-underline">
          {setup.saved ? "Edit hours" : "Set it up"}
        </Link>
      </div>
      {!setup.saved ? (
        <p className="m-0 text-[14px] text-text-secondary">Say when you take calls so people can book you.</p>
      ) : (
        <>
          <p className="m-0 text-[14px] text-text-secondary">
            {hourRows(setup.settings).map((r) => `${r.days}, ${r.hours}`).join("; ")}. {limitText(setup.settings.max_per_day)}.
          </p>
          {setup.paused ? (
            <div className="flex items-center justify-between gap-3 border-y border-border-subtle py-3 text-[14px] text-ink">
              <span>Bookings are paused.</span>
              <TextAction onClick={() => void setPaused(false).then(load)}>Resume</TextAction>
            </div>
          ) : (
            <div className="border-t border-border-subtle">
              {openDays.map((day) => (
                <div key={day.date} className="flex gap-3 border-b border-border-subtle py-2.5 text-[14px]">
                  <span className="w-24 shrink-0 font-medium text-ink">{dateLabel(day.date)}</span>
                  <span className="text-text-secondary">{day.slots.slice(0, 3).map((s) => timeIn(s, zone)).join(", ")}</span>
                </div>
              ))}
              {preview && !openDays.length && <p className="m-0 py-3 text-[14px] text-text-muted">Nothing is open in the next two weeks.</p>}
            </div>
          )}
          {next && <p className="m-0 text-[14px] text-text-secondary">Next call: <span className="font-medium text-ink">{whenLabel(next, zone)}</span></p>}
          <strong className="text-[14px] text-ink">Something changed?</strong>
          <TellWi settings={setup.settings} placeholder="Tell Wi, like “I'm away next week”" chips={CHIPS} onProposal={proposed} />
          {lost && <p className="caption m-0 text-text-secondary">{lost}</p>}
          {change && <ConfirmChange key={change.n} change={change.change} onClose={() => setChange(null)} onDone={() => void load()} />}
        </>
      )}
    </section>
  );
}
