// A one-off change Wi proposed: how to ask about it, do it and undo it.
import { addTimeOff, deleteTimeOff } from "@/lib/api/calendar";
import { addOpening, deleteOpening, putSetup, setPaused, type Proposal, type Settings } from "@/lib/availability/api";
import { clock, dateLabel, summary } from "@/lib/availability/format";

export interface Change {
  title: string;
  body: string;
  yes: string;
  done: string;
  /** Does it; resolves to the way back. */
  apply: () => Promise<() => Promise<unknown>>;
}

export function changeFor(proposal: Proposal, current: Settings): Change | null {
  const { intent, date_from: from, date_to: to, start_minute: start, end_minute: end, settings } = proposal;
  const kept = "Calls already booked stay on unless you cancel them.";
  if (intent === "pause" || intent === "resume") {
    const pause = intent === "pause";
    return {
      title: pause ? "Pause all bookings?" : "Take bookings again?",
      body: pause ? `Your hours are kept for when you're back. ${kept}` : "Your usual hours apply.",
      yes: pause ? "Pause bookings" : "Resume",
      done: pause ? "Bookings paused." : "Bookings are on.",
      apply: async () => { await setPaused(pause); return () => setPaused(!pause); },
    };
  }
  if (intent === "close_dates" && from && to) {
    const label = from === to ? dateLabel(from) : `${dateLabel(from)} – ${dateLabel(to)}`;
    return {
      title: `Close ${label}?`, body: kept, yes: "Close", done: `Closed ${label}.`,
      apply: async () => {
        const row = await addTimeOff({ starts_on: from, ends_on: to });
        return () => deleteTimeOff(row.id);
      },
    };
  }
  if (intent === "open_window" && from && start !== null && end !== null) {
    const label = `${dateLabel(from)}, ${clock(start)} – ${clock(end)}`;
    return {
      title: `Open ${label}?`, body: "Just this once. Your usual hours stay the same.", yes: "Open it",
      done: `Open ${label}.`,
      apply: async () => {
        const row = await addOpening({ on_date: from, start_minute: start, end_minute: end });
        return () => deleteOpening(row.id);
      },
    };
  }
  if (intent === "change_hours" && settings) {
    return {
      title: "Change your usual week?", body: summary(settings), yes: "Change it", done: "Your hours are updated.",
      apply: async () => { await putSetup(settings); return () => putSetup(current); },
    };
  }
  return null;
}
