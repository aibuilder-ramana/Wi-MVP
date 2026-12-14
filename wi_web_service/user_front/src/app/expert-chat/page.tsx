"use client";
// A chat with one expert (/expert-chat?id=...), then booking a call: pick a
// time, pay, booked. Data from /api/experts (wi_expert/demo_experts): for now a
// dummy expert with scripted replies and a demo payment (nothing is charged).
import Link from "next/link";
import { useCallback, useEffect, useMemo, useRef, useState, type FormEvent, type KeyboardEvent } from "react";
import { ArrowUpIcon, CheckIcon, ChevronLeftIcon, Spinner, cn } from "@/components/ui";
import { buttonGhost, buttonPrimary, buttonSecondary } from "@/components/wi/parts";
import { useShellTitle } from "@/components/wi/ShellTitle";
import { ApiError } from "@/lib/api/client";
import {
  bookExpert,
  getExpert,
  getExpertMessages,
  getExpertSlots,
  rupees,
  sendToExpert,
  type Expert,
  type ExpertBooking,
  type ExpertMessage,
  type ExpertSlot,
  type PayWith,
} from "@/lib/api/experts";

type View = "chat" | "time" | "pay" | "done";

const firstName = (name: string) => name.replace(/^Dr\.?\s+/i, "").split(" ")[0];

const selectedChip = "bg-tint-selected text-brand-blue shadow-[inset_0_0_0_1.5px_var(--brand-blue)]";

export default function ExpertChat() {
  const [id, setId] = useState("");
  const [expert, setExpert] = useState<Expert | null>(null);
  const [messages, setMessages] = useState<ExpertMessage[]>([]);
  const [failed, setFailed] = useState<string | null>(null);
  const [draft, setDraft] = useState("");
  const [sending, setSending] = useState(false);
  const [view, setView] = useState<View>("chat");
  const [slot, setSlot] = useState<ExpertSlot | null>(null);
  const [note, setNote] = useState("");
  const [booking, setBooking] = useState<ExpertBooking | null>(null);
  const endRef = useRef<HTMLDivElement>(null);

  useShellTitle(expert?.name ?? "", expert?.headline, expert?.initials, expert?.demo ? "Demo" : undefined);

  // The id is read after mount: the static export has no query string at build time.
  useEffect(() => {
    const timer = window.setTimeout(() => setId(new URLSearchParams(window.location.search).get("id") ?? ""), 0);
    return () => window.clearTimeout(timer);
  }, []);

  useEffect(() => {
    if (!id) return;
    let live = true;
    Promise.all([getExpert(id), getExpertMessages(id)]).then(
      ([e, m]) => {
        if (!live) return;
        setExpert(e);
        setMessages(m);
      },
      (e) => live && setFailed(e instanceof ApiError && e.status === 404 ? "This expert isn't available." : "Couldn't open this chat. Please try again."),
    );
    return () => {
      live = false;
    };
  }, [id]);

  useEffect(() => {
    if (view === "chat") endRef.current?.scrollIntoView({ block: "end" });
  }, [messages, sending, view]);

  const send = useCallback(
    async (text: string) => {
      if (!id || !text.trim() || sending) return;
      setSending(true);
      const pending: ExpertMessage = { id: `local-${Date.now()}`, role: "user", text, kind: "text", at: new Date().toISOString() };
      setMessages((m) => [...m, pending]);
      try {
        const [sent, reply] = await sendToExpert(id, text);
        setMessages((m) => [...m.filter((x) => x.id !== pending.id), sent, reply]);
      } catch {
        setMessages((m) => m.filter((x) => x.id !== pending.id));
        setDraft(text);
      } finally {
        setSending(false);
      }
    },
    [id, sending],
  );

  const submit = (event?: FormEvent) => {
    event?.preventDefault();
    const text = draft.trim();
    if (!text) return;
    setDraft("");
    void send(text);
  };

  const onKeyDown = (event: KeyboardEvent<HTMLTextAreaElement>) => {
    if (event.key === "Enter" && !event.shiftKey && !event.nativeEvent.isComposing) {
      event.preventDefault();
      submit();
    }
  };

  const startBooking = (chosen: ExpertSlot | null = null) => {
    setSlot(chosen);
    setView("time");
  };

  const booked = async () => {
    setView("done");
    if (id) setMessages(await getExpertMessages(id).catch(() => messages));
    if (id) setExpert(await getExpert(id).catch(() => expert));
  };

  if (failed) {
    return (
      <div className="flex flex-col items-start gap-3 px-4 py-8 sm:px-8">
        <p className="m-0 text-sm text-text-secondary">{failed}</p>
        <Link href="/" className={buttonSecondary}>
          Back to Wi
        </Link>
      </div>
    );
  }
  if (!expert) {
    return (
      <div className="flex justify-center py-20">
        <Spinner size={22} className="text-text-muted" />
      </div>
    );
  }

  const first = firstName(expert.name);

  return (
    <div className="flex min-h-0 flex-1">
      <section aria-label={view === "chat" ? `Chat with ${first}` : "Book a call"} className="flex min-w-0 flex-1 flex-col">
        {view === "chat" && (
          <>
            <div className="flex items-center gap-3 border-b border-border-subtle px-4 py-2.5 xl:hidden">
              <span className="flex-1 text-[13px] text-text-secondary">
                <b className="font-semibold text-ink">{rupees(expert.price)}</b> · {expert.call_minutes}-min video call
              </span>
              <button type="button" onClick={() => startBooking()} className={cn(buttonPrimary, "rounded-pill")}>
                Book a call
              </button>
            </div>
            <div className="flex-1 overflow-y-auto">
              <div className="mx-auto flex w-full max-w-[680px] flex-col gap-5 px-4 pb-4 pt-6 sm:px-6">
                {expert.demo && (
                  <span className="self-center rounded-pill bg-surface-subtle px-3 py-1 text-xs text-text-secondary">
                    Demo expert: replies are scripted and nothing is charged
                  </span>
                )}
                {messages.map((m) =>
                  m.role === "user" ? (
                    <div key={m.id} className="max-w-[80%] self-end whitespace-pre-wrap break-words rounded-xl bg-surface-subtle px-3.5 py-2.5 text-sm leading-[21px]">
                      {m.text}
                    </div>
                  ) : m.role === "event" ? (
                    <span key={m.id} className="inline-flex items-center gap-1.5 self-center rounded-pill bg-success-tint px-3 py-1 text-xs font-medium text-success">
                      <CheckIcon size={12} strokeWidth={2.5} />
                      {m.text}
                    </span>
                  ) : (
                    <div key={m.id} className="flex flex-col gap-1.5">
                      <span className="text-xs text-text-muted">{first}</span>
                      <p className="answer m-0 whitespace-pre-wrap">{m.text}</p>
                      {m.kind === "slots" && !!m.slots?.length && !expert.next_call && (
                        <SlotOffer expert={expert} slots={m.slots} onBook={startBooking} />
                      )}
                    </div>
                  ),
                )}
                {sending && (
                  <span className="stepline" aria-live="polite">
                    <Spinner size={13} /> {first} is typing…
                  </span>
                )}
                <div ref={endRef} />
              </div>
            </div>
            <div className="sticky bottom-0 bg-surface-card px-4 pb-4 pt-2 sm:px-6">
              <form
                onSubmit={submit}
                className="mx-auto flex max-w-[680px] items-end gap-2 rounded-[20px] border border-border-control bg-surface-card py-2 pl-4 pr-2.5 focus-within:border-text-muted"
              >
                <label htmlFor="expert-message" className="sr-only">
                  Message {first}
                </label>
                <textarea
                  id="expert-message"
                  rows={1}
                  value={draft}
                  onChange={(e) => setDraft(e.target.value)}
                  onKeyDown={onKeyDown}
                  placeholder={`Message ${first}`}
                  maxLength={4000}
                  className="max-h-48 min-h-9 flex-1 resize-none bg-transparent py-1.5 text-base leading-[22px] text-ink outline-none [field-sizing:content] placeholder:text-text-muted sm:text-[15px]"
                />
                <button
                  type="submit"
                  aria-label="Send"
                  disabled={!draft.trim() || sending}
                  className="flex size-[34px] shrink-0 items-center justify-center rounded-pill bg-brand-blue text-white hover:bg-brand-blue-hover disabled:bg-surface-sunk disabled:text-text-muted"
                >
                  <ArrowUpIcon size={16} strokeWidth={2.4} />
                </button>
              </form>
              <p className="m-0 mx-auto mt-2 max-w-[680px] text-center text-xs text-text-muted">{first} reads this chat before your call.</p>
            </div>
          </>
        )}

        {view === "time" && (
          <PickTime
            expert={expert}
            chosen={slot}
            note={note}
            onNote={setNote}
            onBack={() => setView("chat")}
            onContinue={(s) => {
              setSlot(s);
              setView("pay");
            }}
          />
        )}

        {view === "pay" && slot && (
          <Pay
            expert={expert}
            slot={slot}
            note={note}
            onBack={() => setView("time")}
            onPaid={(b) => {
              setBooking(b);
              setNote("");
              void booked();
            }}
          />
        )}

        {view === "done" && booking && <Booked expert={expert} booking={booking} onDone={() => setView("chat")} />}
      </section>

      <aside aria-label={`About ${first}`} className="hidden w-[300px] shrink-0 flex-col gap-[18px] border-l border-border-subtle bg-surface-page p-5 xl:flex">
        <div className="flex items-center gap-3">
          <span className="flex size-12 shrink-0 items-center justify-center rounded-pill bg-surface-sunk text-base font-semibold text-text-secondary">
            {expert.initials}
          </span>
          <div className="flex min-w-0 flex-col gap-0.5">
            <span className="text-sm font-semibold">{expert.name}</span>
            <span className="text-xs text-text-muted">
              ★ {expert.rating} ({expert.reviews}) · {expert.years} years · {expert.city}
            </span>
          </div>
        </div>
        <p className="m-0 text-[13px] leading-[18px] text-text-secondary">{expert.about}</p>
        <div className="flex flex-col gap-2.5 rounded-xl border border-border-subtle bg-surface-card p-3.5">
          <span className="text-[13px] font-semibold">
            {rupees(expert.price)} · {expert.call_minutes}-min video call
          </span>
          {expert.next_call ? (
            <span className="text-xs text-success">
              Booked: {expert.next_call.day}, {expert.next_call.time}
            </span>
          ) : (
            <button type="button" onClick={() => startBooking()} className={cn(buttonPrimary, "w-full")}>
              Book a call
            </button>
          )}
          {expert.demo && <span className="text-xs text-text-muted">Demo: nothing is charged.</span>}
        </div>
        <div className="flex flex-col gap-1.5">
          <span className="text-xs font-medium text-text-muted">Helps with</span>
          <div className="flex flex-wrap gap-1.5">
            {expert.expertise.map((x) => (
              <span key={x} className="inline-flex h-6 items-center rounded-pill bg-surface-subtle px-2.5 text-xs text-text-secondary">
                {x}
              </span>
            ))}
          </div>
        </div>
        <div className="flex flex-col gap-1">
          <span className="text-xs font-medium text-text-muted">Languages</span>
          <span className="text-[13px] text-text-secondary">{expert.languages.join(", ")}</span>
        </div>
        <div className="flex flex-col gap-1">
          <span className="text-xs font-medium text-text-muted">Public link</span>
          <span className="text-[13px] text-text-secondary">{expert.link}</span>
        </div>
      </aside>
    </div>
  );
}

/** The times the expert offers inside the chat. */
function SlotOffer({ expert, slots, onBook }: { expert: Expert; slots: ExpertSlot[]; onBook: (s: ExpertSlot) => void }) {
  const [chosen, setChosen] = useState(slots[0]);
  return (
    <div className="mt-1 flex max-w-[420px] flex-col gap-2.5 rounded-xl border border-border-subtle bg-surface-card p-3">
      <span className="text-[13px] font-semibold">
        Book {expert.call_minutes} min with {firstName(expert.name)} · {rupees(expert.price)}
      </span>
      <div className="flex flex-wrap gap-1.5">
        {slots.map((s) => (
          <button
            key={s.id}
            type="button"
            aria-pressed={s.id === chosen.id}
            onClick={() => setChosen(s)}
            className={cn("inline-flex h-9 items-center rounded-pill px-3 text-[13px] font-medium sm:h-8", s.id === chosen.id ? selectedChip : "bg-surface-subtle text-ink hover:bg-surface-sunk")}
          >
            {s.day.split(" ")[0]} {s.time}
          </button>
        ))}
      </div>
      <button type="button" onClick={() => onBook(chosen)} className={cn(buttonPrimary, "self-start")}>
        Book {chosen.day.split(" ")[0]} {chosen.time}
      </button>
    </div>
  );
}

function StepHeader({ onBack, back, title, sub }: { onBack: () => void; back: string; title: string; sub: string }) {
  return (
    <div className="flex flex-col gap-3">
      <button type="button" onClick={onBack} className={cn(buttonGhost, "-ml-2 self-start px-2")}>
        <ChevronLeftIcon size={16} /> {back}
      </button>
      <div className="flex flex-col gap-1">
        <h2 className="m-0 text-[22px] font-semibold leading-7 tracking-[-0.02em]">{title}</h2>
        <p className="m-0 text-[13px] text-text-secondary">{sub}</p>
      </div>
    </div>
  );
}

function Summary({ expert, slot }: { expert: Expert; slot: ExpertSlot | null }) {
  return (
    <div className="flex flex-col gap-2 rounded-xl border border-border-subtle bg-surface-card p-4 text-[13px]">
      <div className="flex justify-between">
        <span className="text-text-secondary">Video call · {expert.call_minutes} min</span>
        <span>{slot ? `${slot.day}, ${slot.time}` : "Pick a time"}</span>
      </div>
      <div className="flex justify-between font-semibold">
        <span>Total</span>
        <span>{rupees(expert.price)}</span>
      </div>
    </div>
  );
}

function PickTime({
  expert,
  chosen,
  note,
  onNote,
  onBack,
  onContinue,
}: {
  expert: Expert;
  chosen: ExpertSlot | null;
  note: string;
  onNote: (n: string) => void;
  onBack: () => void;
  onContinue: (s: ExpertSlot) => void;
}) {
  const [slots, setSlots] = useState<ExpertSlot[] | null>(null);
  const [day, setDay] = useState(chosen?.day ?? "");
  const [pick, setPick] = useState<ExpertSlot | null>(chosen);

  useEffect(() => {
    let live = true;
    getExpertSlots(expert.id).then(
      (s) => {
        if (!live) return;
        setSlots(s);
        setDay((d) => d || s[0]?.day || "");
      },
      () => live && setSlots([]),
    );
    return () => {
      live = false;
    };
  }, [expert.id]);

  const days = useMemo(() => Array.from(new Set((slots ?? []).map((s) => s.day))), [slots]);
  const times = (slots ?? []).filter((s) => s.day === day);

  return (
    <div className="flex-1 overflow-y-auto">
      <div className="flex w-full max-w-[680px] flex-col gap-5 px-4 py-6 sm:px-8">
        <StepHeader onBack={onBack} back="Back to chat" title="Pick a time" sub={`${expert.call_minutes}-min video call with ${expert.name}. Times are in IST.`} />
        {!slots ? (
          <Spinner size={20} className="text-text-muted" />
        ) : (
          <>
            <div role="group" aria-label="Day" className="flex gap-1.5 overflow-x-auto">
              {days.map((d) => {
                const [wd, ...rest] = d.split(" ");
                return (
                  <button
                    key={d}
                    type="button"
                    aria-pressed={d === day}
                    onClick={() => setDay(d)}
                    className={cn("flex min-w-16 flex-1 flex-col items-center gap-0.5 rounded-[10px] px-2 py-2", d === day ? selectedChip : "bg-surface-subtle hover:bg-surface-sunk")}
                  >
                    <span className="text-xs">{wd}</span>
                    <span className="text-[15px] font-semibold">{rest.join(" ")}</span>
                  </button>
                );
              })}
            </div>
            <div className="flex flex-col gap-2">
              <span className="text-xs font-medium text-text-muted">{day}</span>
              <div className="flex flex-wrap gap-2">
                {times.map((s) => (
                  <button
                    key={s.id}
                    type="button"
                    aria-pressed={pick?.id === s.id}
                    onClick={() => setPick(s)}
                    className={cn("inline-flex h-10 items-center rounded-pill px-3.5 text-[13px] font-medium sm:h-8", pick?.id === s.id ? selectedChip : "bg-surface-subtle text-ink hover:bg-surface-sunk")}
                  >
                    {s.time}
                  </button>
                ))}
              </div>
            </div>
            <div className="flex flex-col gap-1.5">
              <label htmlFor="booking-note" className="text-[13px] text-text-secondary">
                Anything else for {firstName(expert.name)}? <span className="text-text-muted">· optional</span>
              </label>
              <input
                id="booking-note"
                value={note}
                onChange={(e) => onNote(e.target.value)}
                maxLength={1000}
                placeholder="e.g. I have a standing desk at home"
                className="h-11 rounded-md border border-border-control bg-surface-card px-3 text-base text-ink outline-none focus:border-brand-blue sm:h-9 sm:text-sm"
              />
            </div>
            <Summary expert={expert} slot={pick} />
            <button type="button" disabled={!pick} onClick={() => pick && onContinue(pick)} className={cn(buttonPrimary, "self-start rounded-pill px-6")}>
              Continue · {rupees(expert.price)}
            </button>
          </>
        )}
      </div>
    </div>
  );
}

const PAY_OPTIONS: { key: PayWith; title: string; sub: string }[] = [
  { key: "upi", title: "UPI", sub: "Google Pay, PhonePe, Paytm or any UPI app" },
  { key: "card", title: "Card", sub: "Debit or credit card" },
  { key: "netbanking", title: "Netbanking", sub: "All major banks" },
];

function Pay({
  expert,
  slot,
  note,
  onBack,
  onPaid,
}: {
  expert: Expert;
  slot: ExpertSlot;
  note: string;
  onBack: () => void;
  onPaid: (b: ExpertBooking) => void;
}) {
  const [method, setMethod] = useState<PayWith>("upi");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const pay = async () => {
    setBusy(true);
    setError(null);
    try {
      onPaid(await bookExpert(expert.id, slot.id, note, method));
    } catch (e) {
      setError(e instanceof ApiError ? e.message : "That didn't go through. Please try again.");
      setBusy(false);
    }
  };

  return (
    <div className="flex-1 overflow-y-auto">
      <div className="flex w-full max-w-[680px] flex-col gap-5 px-4 py-6 sm:px-8">
        <StepHeader onBack={onBack} back="Change time" title={`Pay ${rupees(expert.price)}`} sub={`${slot.day}, ${slot.time} with ${expert.name}.`} />
        <div role="radiogroup" aria-label="Pay with" className="flex flex-col gap-2">
          {PAY_OPTIONS.map((o) => (
            <button
              key={o.key}
              type="button"
              role="radio"
              aria-checked={method === o.key}
              onClick={() => setMethod(o.key)}
              className={cn(
                "flex items-center gap-3 rounded-xl border bg-surface-card p-3.5 text-left",
                method === o.key ? "border-brand-blue shadow-[inset_0_0_0_0.5px_var(--brand-blue)]" : "border-border-subtle hover:bg-surface-page",
              )}
            >
              <span
                aria-hidden="true"
                className={cn("size-[18px] shrink-0 rounded-pill border-[1.5px]", method === o.key ? "border-[5px] border-brand-blue" : "border-border-control")}
              />
              <span className="flex flex-col">
                <span className="text-[13px] font-semibold">{o.title}</span>
                <span className="text-xs text-text-muted">{o.sub}</span>
              </span>
            </button>
          ))}
        </div>
        <Summary expert={expert} slot={slot} />
        {expert.demo && (
          <p className="m-0 rounded-md bg-warning-tint px-3 py-2 text-[13px] text-warning-ink">Demo payment: nothing is charged and no money moves.</p>
        )}
        {error && (
          <p className="m-0 text-[13px] text-danger-text" role="alert">
            {error}
          </p>
        )}
        <button type="button" disabled={busy} onClick={() => void pay()} className={cn(buttonPrimary, "self-start rounded-pill px-6")}>
          {busy ? "Paying…" : `Pay ${rupees(expert.price)}`}
        </button>
      </div>
    </div>
  );
}

function Booked({ expert, booking, onDone }: { expert: Expert; booking: ExpertBooking; onDone: () => void }) {
  const first = firstName(expert.name);
  const rows = [
    `${first} has your chat and will read it before the call`,
    `${rupees(booking.price)} · ${booking.payment.status === "demo" ? "demo payment, nothing charged" : "paid"}`,
    "Wi reminds you before the call",
  ];
  return (
    <div className="flex-1 overflow-y-auto">
      <div className="flex w-full max-w-[680px] flex-col gap-5 px-4 py-8 sm:px-8">
        <span className="inline-flex h-[22px] items-center gap-1 self-start rounded-pill bg-success-tint px-2 text-xs font-medium text-success">
          <CheckIcon size={12} strokeWidth={2.5} /> Booked
        </span>
        <h2 className="m-0 text-[22px] font-semibold leading-7 tracking-[-0.02em]">
          {booking.slot.day}, {booking.slot.time} with {first}
        </h2>
        <div className="flex flex-col">
          {rows.map((r) => (
            <div key={r} className="flex min-h-12 items-center gap-3 border-b border-border-subtle text-[13px]">
              <span className="g g-done" aria-hidden="true" />
              {r}
            </div>
          ))}
        </div>
        <button type="button" onClick={onDone} className={cn(buttonPrimary, "self-start rounded-pill px-6")}>
          Back to chat with {first}
        </button>
      </div>
    </div>
  );
}
