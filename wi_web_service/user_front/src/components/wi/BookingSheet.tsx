"use client";
// Book a consultation straight from Wi's expert card (owner, 2026-12-19): a sheet over the
// main chat, no trip through the expert chat. The call length, one of the next open
// times (shown in the user's own time), and a note: the user's question, which they
// can edit, is exactly what the expert sees. One tap books (lib/api/experts.ts
// bookFromCard); the chat with the expert holds the note and the booking.
import Link from "next/link";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { CheckIcon, CloseIcon, Spinner, cn } from "@/components/ui";
import { ApiError } from "@/lib/api/client";
import { useDialog } from "@/lib/useDialog";
import {
  type BookingOptions,
  type Booked,
  bookFromCard,
  expertChatHref,
  getBookingOptions,
} from "@/lib/api/experts";

export const timeLabel = (iso: string) =>
  new Date(iso).toLocaleString(undefined, { weekday: "short", day: "numeric", month: "short", hour: "numeric", minute: "2-digit" });

/** The user's time zone, short ("EST", "GMT+5:30"), for "your time". */
const zoneName = () =>
  new Intl.DateTimeFormat(undefined, { timeZoneName: "short" }).formatToParts(new Date())
    .find((p) => p.type === "timeZoneName")?.value ?? "";

export function BookingSheet({ expertId, suggestionId, firstName, headline, question, fallbackHref, onBooked, onClose }: {
  expertId: string; suggestionId: string | null; firstName: string; headline: string | null; question: string;
  /** The expert chat, to ask for other times when none are open. */
  fallbackHref: string;
  onBooked: (booked: Booked, label: string) => void;
  onClose: () => void;
}) {
  const [expert, setExpert] = useState<BookingOptions | null>(null);
  const [loading, setLoading] = useState(true);
  const [failed, setFailed] = useState(false);
  const [minutes, setMinutes] = useState<number | null>(null);
  const [startsAt, setStartsAt] = useState<string | null>(null);
  const [note, setNote] = useState(question);
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState<string | null>(null);
  const [booked, setBooked] = useState<Booked | null>(null);
  // One key for this sheet: a retried request returns the booking already made.
  const [bookingKey] = useState(() => crypto.randomUUID());
  const dialog = useRef<HTMLDivElement>(null);
  useDialog(dialog, true);
  // Only the latest load counts; a closed sheet ignores a late answer.
  const loadSeq = useRef(0);
  const first = firstName;

  /** Fetch the expert's prices and open times; `keep`: the call length to stay on. */
  const fetchTimes = useCallback((keep: number | null) => {
    const seq = ++loadSeq.current;
    getBookingOptions(expertId).then((found) => {
      if (seq !== loadSeq.current) return;
      const lengths = found.offerings.map((o) => o.duration_minutes);
      const length = keep !== null && lengths.includes(keep) ? keep : (lengths[0] ?? null);
      setExpert(found);
      setMinutes(length);
      setStartsAt(found.open_times_by_length[String(length)]?.[0]?.starts_at ?? null);
      setFailed(false);
      setLoading(false);
    }, () => {
      if (seq !== loadSeq.current) return;
      setFailed(true);
      setLoading(false);
    });
  }, [expertId]);

  useEffect(() => {
    fetchTimes(null);
    return () => { loadSeq.current += 1; };   // closed: ignore what comes back
  }, [fetchTimes]);

  /** Fresh times after a taken slot or a failed load: the old choice is cleared and
   *  Book stays off until the new times are back. */
  const refresh = () => {
    setLoading(true);
    setStartsAt(null);
    fetchTimes(minutes);
  };

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => e.key === "Escape" && !busy && onClose();
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [busy, onClose]);

  const times = useMemo(() => (minutes ? expert?.open_times_by_length[String(minutes)] ?? [] : []), [expert, minutes]);
  const offering = expert?.offerings.find((o) => o.duration_minutes === minutes);

  const book = async () => {
    if (!minutes || !startsAt || !note.trim() || busy || loading) return;
    setBusy(true);
    setNotice(null);
    try {
      const done = await bookFromCard(expertId, minutes, startsAt, note.trim(), suggestionId, bookingKey);
      setBooked(done);
      onBooked(done, timeLabel(done.starts_at));
    } catch (e) {
      if (e instanceof ApiError && e.code === "slot_taken") {
        setNotice("That time was just taken. Pick another one.");
        refresh();                              // the taken time is gone before Book is on again
      } else if (e instanceof ApiError && e.code === "too_many_bookings") {
        setNotice(`You already have the most upcoming consultations with ${first}. Message them to change one.`);
      } else {
        setNotice(e instanceof ApiError ? e.message : "Couldn't book. Please try again.");
      }
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="fixed inset-0 z-50 flex items-end justify-center bg-black/45 backdrop-blur-[2px] sm:items-center sm:p-4"
         onClick={() => !busy && onClose()}>
      <div ref={dialog} role="dialog" aria-modal="true" aria-labelledby="wi-book-title" onClick={(e) => e.stopPropagation()}
           className="relative flex max-h-[92dvh] w-full max-w-[460px] flex-col gap-5 overflow-y-auto rounded-t-3xl bg-surface-card px-6 pb-6 pt-6 shadow-card sm:rounded-3xl">
        <button type="button" aria-label="Close" onClick={onClose} disabled={busy}
                className="absolute right-3.5 top-3.5 flex size-8 items-center justify-center rounded-full text-text-muted hover:bg-surface-subtle hover:text-ink">
          <CloseIcon size={16} />
        </button>

        {booked ? (
          <div className="flex flex-col items-center gap-3 py-2 text-center">
            <span className="flex size-11 items-center justify-center rounded-full bg-success-tint text-success">
              <CheckIcon size={22} />
            </span>
            <h2 id="wi-book-title" className="m-0 text-[20px] font-semibold leading-7 text-ink">Booked with {first}</h2>
            <p className="m-0 text-[15px] text-ink">{timeLabel(booked.starts_at)} · {booked.duration_minutes} min, on video</p>
            <p className="m-0 text-[13.5px] text-text-secondary">{first} has your note. The invite and a reminder come to you on WhatsApp.</p>
            <div className="mt-2 flex w-full gap-2">
              <Link href={expertChatHref(booked.chat_id)}
                    className="inline-flex h-button flex-1 items-center justify-center rounded-md border border-border-control text-sm font-semibold text-ink no-underline hover:bg-surface-subtle hover:text-ink">
                Message {first}
              </Link>
              <button type="button" onClick={onClose}
                      className="inline-flex h-button flex-1 items-center justify-center rounded-md bg-brand-blue text-sm font-semibold text-white hover:bg-brand-blue-hover">
                Done
              </button>
            </div>
          </div>
        ) : (
          <>
            <div className="flex flex-col gap-1 pr-8">
              <h2 id="wi-book-title" className="m-0 text-[20px] font-semibold leading-7 text-ink">Book a consultation with {first}</h2>
              {headline && <p className="m-0 text-[13.5px] text-text-secondary">{headline}</p>}
            </div>

            {failed && !loading ? (
              <div className="flex flex-col items-start gap-2">
                <p className="m-0 text-sm text-text-secondary">Couldn&apos;t load {first}&apos;s times.</p>
                <button type="button" onClick={refresh}
                        className="h-button rounded-md border border-border-control px-3.5 text-sm font-semibold text-ink hover:bg-surface-subtle">
                  Retry
                </button>
              </div>
            ) : !expert ? (
              <div className="flex justify-center py-8"><Spinner size={20} className="text-text-muted" /></div>
            ) : (
              <>
                {expert.offerings.length > 1 && (
                  <div className="flex flex-wrap gap-2" role="radiogroup" aria-label="Consultation length">
                    {expert.offerings.map((o) => (
                      <button key={o.duration_minutes} type="button" role="radio" aria-checked={o.duration_minutes === minutes}
                              onClick={() => {
                                setMinutes(o.duration_minutes);
                                setStartsAt(expert.open_times_by_length[String(o.duration_minutes)]?.[0]?.starts_at ?? null);
                              }}
                              className={cn("h-9 rounded-pill border px-3.5 text-[13.5px] font-medium",
                                o.duration_minutes === minutes ? "border-brand-blue bg-brand-blue-subtle text-brand-blue" : "border-border-control text-ink hover:bg-surface-subtle")}>
                        {o.duration_minutes} min · {o.price}
                      </button>
                    ))}
                  </div>
                )}

                {loading ? (
                  // Fresh times on their way: the old ones are gone, nothing to tap.
                  <div className="flex justify-center py-5"><Spinner size={18} className="text-text-muted" /></div>
                ) : times.length ? (
                  <div className="flex flex-col gap-2">
                    <span className="text-[13px] font-medium text-text-secondary">Next open times, your time ({zoneName()})</span>
                    <div className="flex flex-wrap gap-2" role="radiogroup" aria-label="Time">
                      {times.map((t) => (
                        <button key={t.starts_at} type="button" role="radio" aria-checked={t.starts_at === startsAt}
                                onClick={() => setStartsAt(t.starts_at)}
                                className={cn("h-10 rounded-pill border px-4 text-[14px]",
                                  t.starts_at === startsAt ? "border-brand-blue bg-brand-blue-subtle font-medium text-brand-blue" : "border-transparent bg-surface-subtle text-ink hover:bg-surface-sunk")}>
                          {timeLabel(t.starts_at)}
                        </button>
                      ))}
                    </div>
                  </div>
                ) : (
                  <div className="flex flex-col gap-2 rounded-xl bg-surface-subtle px-4 py-3">
                    <p className="m-0 text-sm text-ink">No open times in the next days.</p>
                    <Link href={fallbackHref} className="text-sm font-medium text-brand-blue">Ask {first} for other times</Link>
                  </div>
                )}

                <label className="flex flex-col gap-1.5">
                  <span className="text-[13px] font-medium text-text-secondary">Note for {first}</span>
                  <textarea value={note} onChange={(e) => setNote(e.target.value)} rows={4} maxLength={4000}
                            className="resize-none rounded-xl border border-border-control bg-surface-card px-3.5 py-2.5 text-[14px] leading-5 text-ink outline-none focus:border-brand-blue" />
                  <span className="caption text-text-muted">{first} sees this note with your booking, to prepare.</span>
                </label>

                {notice && <p role="alert" className="m-0 text-[13.5px] text-danger-text">{notice}</p>}

                <p className="caption m-0 text-text-muted">No payment is taken yet: booking is free while Wi is in beta.</p>
                <button type="button" onClick={() => void book()} disabled={!startsAt || !note.trim() || busy || loading}
                        className="inline-flex h-button items-center justify-center gap-2 rounded-md bg-brand-blue text-sm font-semibold text-white hover:bg-brand-blue-hover disabled:opacity-50">
                  {busy || loading ? <Spinner size={16} /> : startsAt ? `Book ${timeLabel(startsAt)}${offering ? ` · ${offering.price}` : ""}` : "Book"}
                </button>
              </>
            )}
          </>
        )}
      </div>
    </div>
  );
}
