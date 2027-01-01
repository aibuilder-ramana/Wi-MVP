"use client";
// Set or change availability: Tell Wi, the hours, a live preview, and the
// confirmation after saving. Editing with booked calls is this same screen.
import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";
import { Button, Callout, Screen, ScreenHeader, ScreenTitle, TextAction } from "@/components/ui";
import { getPreview, getSetup, putSetup, type Preview, type Proposal, type Settings, type Setup } from "@/lib/availability/api";
import { dateLabel, hourRows, limitText, summary, timeIn } from "@/lib/availability/format";
import { changeFor, type Change } from "./actions";
import { ConfirmChange } from "./ConfirmChange";
import { HoursForm } from "./HoursForm";
import { TellWi } from "./TellWi";
import { WeekPreview } from "./WeekPreview";

const CARD = "flex min-w-0 flex-col gap-4 rounded-2xl border border-border-subtle bg-surface-card p-5";
const CHIPS = ["Weekdays after 6, two calls at most", "Tuesdays and Thursdays, 5 to 8", "Saturday mornings only"];

export function AvailabilitySetup({ initial }: { initial: Setup }) {
  const router = useRouter();
  const [setup, setSetup] = useState(initial);
  const [draft, setDraft] = useState<Settings>(() => (
    // Before the first save, start in the device's zone.
    initial.saved ? initial.settings : { ...initial.settings, timezone: Intl.DateTimeFormat().resolvedOptions().timeZone || initial.settings.timezone }
  ));
  const [preview, setPreview] = useState<Preview | null>(null);
  const [said, setSaid] = useState<{ text: string; answer: string; note: string; before: Settings | null } | null>(null);
  const [change, setChange] = useState<Change | null>(null);
  const [saving, setSaving] = useState(false);
  const [done, setDone] = useState(false);
  const [error, setError] = useState("");
  const [copied, setCopied] = useState(false);
  const [reload, setReload] = useState(0);
  const open = draft.windows.some((ranges) => ranges.length);

  useEffect(() => {
    const abort = new AbortController();
    const timer = window.setTimeout(() => {
      getPreview(draft, undefined, abort.signal).then(setPreview).catch(() => {
        if (!abort.signal.aborted) setError("We couldn't load the preview.");
      });
    }, 250);
    return () => { abort.abort(); window.clearTimeout(timer); };
  }, [draft, reload]);

  function proposed(proposal: Proposal, text: string) {
    setChange(null);
    if (proposal.intent === "change_hours" && proposal.settings) {
      setSaid({ text, answer: `Got it. I set ${summary(proposal.settings)}`, note: proposal.note, before: draft });
      setDraft(proposal.settings);
      return;
    }
    const oneOff = setup.saved ? changeFor(proposal, draft) : null;
    setChange(oneOff);
    const answer = oneOff ? "" : proposal.intent === "unclear"
      ? proposal.note || "I didn't catch a day or a time in that. Something like “Tuesdays and Thursdays, 5 to 8” works."
      : "Set your usual week and start taking bookings first. Then tell me about days off or one-off times.";
    setSaid({ text, answer, note: proposal.intent === "unclear" ? "" : proposal.note, before: null });
  }

  async function save() {
    setSaving(true);
    setError("");
    try {
      const saved = await putSetup(draft);
      setSetup({ ...setup, saved: true, settings: saved });
      setDone(true);
    } catch {
      setError("We couldn't save that. Please try again.");
    } finally {
      setSaving(false);
    }
  }

  const header = <ScreenHeader label="Availability" logo={false} onBack={() => router.push("/me")} backLabel="Back to your expert profile" />;

  if (done) {
    const first = preview?.days.find((day) => day.slots.length);
    return (
      <Screen header={header} wide>
        <ScreenTitle
          title={initial.saved ? "Your hours are updated" : "You're open for bookings"}
          intro={first ? `Your first open time is ${dateLabel(first.date)} at ${timeIn(first.slots[0], draft.timezone)}.` : "Your calendar is full for now. Times open up as it clears."}
        />
        <div className="grid grid-cols-1 gap-5 lg:grid-cols-2">
          <section className={CARD}>
            <div className="flex items-center justify-between"><h2 className="label m-0 text-ink">Your hours</h2><TextAction onClick={() => setDone(false)}>Edit</TextAction></div>
            {[...hourRows(draft), { days: "Calls in a day", hours: limitText(draft.max_per_day) }].map((row) => (
              <div key={row.days} className="flex justify-between gap-3 border-t border-border-subtle pt-2 text-[14px]">
                <span className="text-text-secondary">{row.days}</span><span className="text-right font-medium text-ink">{row.hours}</span>
              </div>
            ))}
            <h2 className="label m-0 border-t border-border-subtle pt-4 text-ink">When someone books</h2>
            <p className="m-0 text-[14px] text-text-secondary">
              {setup.google.connected
                ? "The call goes on your Google Calendar with a Meet link. If you later change that event, or put something on top of it, Wi asks you what to do. It never moves a booking by itself."
                : "The call appears in your Wi Calendar. Connect Google Calendar to add it there with a Meet link."}
            </p>
          </section>
          {/* No address (shouldn't happen once signed up): no empty link to copy. */}
          {setup.public_url && <section className={CARD}>
            <h2 className="label m-0 text-ink">Share your public page</h2>
            <p className="m-0 text-[14px] text-text-secondary">People see your profile and prices, and can book one of your open times.</p>
            <div className="truncate rounded-lg border border-border-subtle bg-surface-subtle px-3 py-2 text-[13px] text-ink">{setup.public_url.replace(/^https?:\/\//, "")}</div>
            <div className="grid grid-cols-2 gap-2">
              <Button size="compact" onClick={() => void navigator.clipboard.writeText(setup.public_url ?? "").then(() => setCopied(true)).catch(() => {})}>{copied ? "Copied" : "Copy link"}</Button>
              <Button size="compact" variant="secondary" href={setup.public_url} external>View page</Button>
            </div>
          </section>}
        </div>
      </Screen>
    );
  }

  return (
    <Screen header={header} wide>
      <ScreenTitle title="When can people book you?" intro="Wi reads your Google Calendar and only offers times you're free. Say when you take calls, or set it below." />

      {(!setup.google.connected || setup.google.error) && (
        <Callout variant="consent">
          {setup.google.connected && setup.google.error !== "reconnect" ? "Wi couldn't check your calendar. Please try again shortly." : <>
          {setup.google.connected ? "Wi can't read your Google Calendar. Reconnect it." : "Connect Google Calendar so Wi never offers a time you're busy."}{" "}
          <a className="font-semibold" href="/experts/calendar/google/connect">{setup.google.connected ? "Reconnect" : "Connect"}</a>
          </>}
        </Callout>
      )}
      {setup.paused && <Callout variant="consent">Bookings are paused. Nobody can book until you resume them from your profile or tell Wi.</Callout>}

      <section aria-label="Tell Wi" className={CARD}>
        <TellWi settings={draft} placeholder="Tell Wi when you take calls, like “weekdays after 6”" chips={CHIPS} onProposal={proposed} />
        {said && (
          <div aria-live="polite" className="flex flex-wrap items-start justify-between gap-3 border-t border-border-subtle pt-3 text-[14px]">
            <div className="min-w-0 flex-1">
              <div className="text-text-muted">You said: {said.text}</div>
              {said.answer && <div className="mt-1 font-medium text-ink">{said.answer}</div>}
              {said.note && <div className="mt-1 text-text-secondary">{said.note}</div>}
            </div>
            {said.before && <TextAction onClick={() => { setDraft(said.before!); setSaid(null); }}>Undo</TextAction>}
          </div>
        )}
        {change && <ConfirmChange change={change} onClose={() => setChange(null)} onDone={() => { setReload((n) => n + 1); void getSetup().then(setSetup); }} />}
      </section>

      <div className="grid grid-cols-1 items-start gap-5 lg:grid-cols-[minmax(0,1fr)_minmax(0,1.6fr)]">
        <section aria-label="Your hours" className={CARD}>
          <HoursForm settings={draft} onChange={(next) => { setDraft(next); setSaid(null); }} offerings={setup.offerings} />
          <Button onClick={() => void save()} busy={saving} disabled={!open} hint={open ? undefined : "Pick at least one day first"}>
            {setup.saved ? "Save changes" : "Start taking bookings"}
          </Button>
          {error && <p role="alert" className="caption m-0 text-center text-warning-ink">{error}</p>}
        </section>
        <section aria-label="Preview" className={CARD}>
          <WeekPreview preview={preview} zone={draft.timezone} />
          {setup.google.connected && (
            <p className="caption m-0 text-text-muted">Wi checks your main Google calendar ({setup.google.email}). To switch accounts, disconnect Google in Wi Connectors first.</p>
          )}
        </section>
      </div>
    </Screen>
  );
}
