"use client";
// /prices: how the expert charges (owner, 2026-12-18), in two steps on one page.
//   1. How do you charge? - one price per consultation, or by time (an hourly rate).
//   2. Per consultation: the session length and its price.
//      By time: the hourly rate and the lengths people can book; each length's price is
//      the rate for that time, rounded to the currency's step (₹50 / $5).
// Both are stored as the same offerings (length + price), so booking works the same.
// The currency and the suggested hourly rate come from the server (ExpertOut.pricing).
import { useRouter } from "next/navigation";
import { useState, type ReactNode } from "react";
import { Button, Callout, Screen, ScreenHeader, TrustNote, cn } from "@/components/ui";
import { ApiError } from "@/lib/api/client";
import { patchExpert } from "@/lib/api/expert";
import type { Currency, ExpertOut, OfferingIn } from "@/lib/api/types";
import { setExpert, useExpert } from "@/lib/expert/store";
import { formatAmount, formatDuration, formatMoney, MAX_DURATION, MIN_DURATION } from "@/lib/onboarding/pricing";

type Mode = "session" | "time";

const LENGTHS = [15, 30, 45, 60, 90, 120];
const STEP_MINOR: Record<Currency, number> = { INR: 5_000, USD: 500 };              // rules.py STEP_MINOR
const LIMITS_MINOR: Record<Currency, [number, number]> = { INR: [5_000, 10_000_000], USD: [500, 200_000] };
const SYMBOL: Record<Currency, string> = { INR: "₹", USD: "$" };

const roundTo = (minor: number, step: number) => Math.max(step, Math.round(minor / step) * step);

/** What the expert has now, read back as a mode (one offering = per consultation). */
function startingPoint(expert: ExpertOut) {
  const offers = [...expert.offerings].sort((a, b) => a.duration_minutes - b.duration_minutes);
  const hourly = expert.pricing.hourly_minor;
  if (offers.length === 1) {
    return { mode: "session" as Mode, length: offers[0].duration_minutes, price: offers[0].price_minor,
             rate: hourly, lengths: [30, 60] };
  }
  if (offers.length > 1) {
    const hour = offers.find((o) => o.duration_minutes === 60);
    const rate = hour ? hour.price_minor : Math.round((offers[0].price_minor / offers[0].duration_minutes) * 60);
    return { mode: "time" as Mode, length: 30, price: roundTo(hourly / 2, STEP_MINOR[expert.pricing.currency]),
             rate, lengths: offers.map((o) => o.duration_minutes) };
  }
  return { mode: null, length: 30, price: roundTo(hourly / 2, STEP_MINOR[expert.pricing.currency]), rate: hourly,
           lengths: [30, 60] };
}

export default function Prices() {
  const state = useExpert();
  const expert = state.expert;
  const router = useRouter();
  const header = <ScreenHeader label="Your prices" logo={false} onBack={() => router.push("/me")} backLabel="Back to Profile" />;
  if (state.status === "loading" || !expert) {
    return (
      <Screen header={header}>
        <div className="flex flex-1 items-center justify-center"><span className="body text-text-secondary">Loading…</span></div>
      </Screen>
    );
  }
  return <PricesForm expert={expert} />;
}

function PricesForm({ expert }: { expert: ExpertOut }) {
  const router = useRouter();
  const currency = expert.pricing.currency;
  const step = STEP_MINOR[currency];
  const [low, high] = LIMITS_MINOR[currency];
  const start = startingPoint(expert);
  const [mode, setMode] = useState<Mode | null>(start.mode);
  const [length, setLength] = useState(start.length);
  const [price, setPrice] = useState(start.price);
  const [rate, setRate] = useState(start.rate);
  const [lengths, setLengths] = useState<number[]>(start.lengths);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState("");

  const back = () => router.push("/me");
  const header = <ScreenHeader label="Your prices" logo={false} onBack={back} backLabel="Back to Profile" />;

  const priceFor = (minutes: number) => roundTo((rate * minutes) / 60, step);
  const offerings: OfferingIn[] = mode === "session"
    ? [{ duration_minutes: length, price_minor: price, currency }]
    : mode === "time" ? [...lengths].sort((a, b) => a - b).map((m) => ({ duration_minutes: m, price_minor: priceFor(m), currency })) : [];
  const problem = !mode ? "Choose how you charge"
    : mode === "session" && (price < low || price > high) ? `Set a price between ${formatMoney(low / 100, currency)} and ${formatMoney(high / 100, currency)}`
    : mode === "session" && price % step ? `Use a multiple of ${formatMoney(step / 100, currency)}`
    : mode === "time" && !lengths.length ? "Choose at least one length"
    : mode === "time" && (rate < low || offerings.some((o) => o.price_minor > high)) ? "Check your hourly rate"
    : "";

  async function save() {
    setSaving(true);
    setError("");
    try {
      setExpert(await patchExpert({ offerings }));
      router.push("/me");
    } catch (err) {
      setError(messageOf(err));
    } finally {
      setSaving(false);
    }
  }

  const summary = mode === "session"
    ? `${formatMoney(price / 100, currency)} for a ${formatDuration(length)} consultation`
    : mode === "time" && lengths.length
      ? `${formatMoney(rate / 100, currency)} per hour · ${lengths.length} length${lengths.length === 1 ? "" : "s"}`
      : "";

  return (
    <Screen
      header={header}
      footer={<>
        <Button disabled={Boolean(problem) || saving} busy={saving} onClick={() => void save()}>Save prices</Button>
        <Button variant="secondary" onClick={back}>Cancel</Button>
      </>}
    >
      <div className="flex flex-col gap-1.5">
        <h1 className="m-0 text-[24px] font-semibold leading-8 tracking-[-0.02em] text-ink">Set your prices</h1>
        <p className="m-0 text-[15px] leading-6 text-text-secondary">
          People see these before they book. Wi suggests {formatMoney(expert.pricing.hourly_minor / 100, currency)} an hour to start; change it any time.
        </p>
      </div>

      <StepCard n={1} title="How do you charge?">
        <div role="radiogroup" aria-label="How you charge" className="grid grid-cols-1 gap-2.5 sm:grid-cols-2">
          <ModeCard on={mode === "session"} onClick={() => setMode("session")} title="Per consultation"
                    detail="One fixed price for a session of a set length." />
          <ModeCard on={mode === "time"} onClick={() => setMode("time")} title="By time"
                    detail="An hourly rate. People pick how long they need." />
        </div>
      </StepCard>

      {mode === "session" && (
        <StepCard n={2} title="Session length and price">
          <Label>How long is a consultation?</Label>
          <Lengths chosen={[length]} onPick={(m) => setLength(m)} single />
          <Label>Price for {formatDuration(length)}</Label>
          <MoneyInput currency={currency} minor={price} onChange={setPrice} />
          <p className="caption m-0 text-text-muted">A multiple of {formatMoney(step / 100, currency)}.</p>
        </StepCard>
      )}

      {mode === "time" && (
        <StepCard n={2} title="Hourly rate and lengths">
          <Label>Your hourly rate</Label>
          <MoneyInput currency={currency} minor={rate} onChange={setRate} suffix="/ hour" />
          <Label>Lengths people can book</Label>
          <Lengths chosen={lengths}
                   onPick={(m) => setLengths((all) => all.includes(m) ? all.filter((x) => x !== m) : [...all, m])} />
          {lengths.length > 0 && (
            <div className="overflow-hidden rounded-xl border border-border-subtle">
              <table className="w-full border-collapse text-[14px]">
                <thead className="bg-surface-subtle text-left text-[12px] uppercase tracking-[0.04em] text-text-muted">
                  <tr><th className="px-3.5 py-2 font-semibold">Length</th><th className="px-3.5 py-2 text-right font-semibold">Price</th></tr>
                </thead>
                <tbody>
                  {[...lengths].sort((a, b) => a - b).map((m) => (
                    <tr key={m} className="border-t border-border-subtle">
                      <td className="px-3.5 py-2.5 text-ink">{formatDuration(m)}</td>
                      <td className="px-3.5 py-2.5 text-right font-medium tabular-nums text-ink">{formatMoney(priceFor(m) / 100, currency)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </StepCard>
      )}

      {(summary || problem) && (
        <p className={cn("m-0 rounded-xl px-4 py-3 text-[14px]", summary && !problem ? "bg-tint-selected font-medium text-ink" : "bg-surface-subtle text-text-secondary")}>
          {problem || `People will see: ${summary}`}
        </p>
      )}
      <TrustNote>Customers see these prices before booking. You can change them any time.</TrustNote>
      {error && <Callout variant="consent">{error}</Callout>}
    </Screen>
  );
}

function StepCard({ n, title, children }: { n: number; title: string; children: ReactNode }) {
  return (
    <section className="flex flex-col gap-3.5 rounded-2xl border border-border-subtle bg-surface-card p-4 sm:p-5">
      <h2 className="m-0 flex items-center gap-2.5 text-[16px] font-semibold text-ink">
        <span className="flex size-6 items-center justify-center rounded-full bg-brand-blue text-[12.5px] font-semibold text-white">{n}</span>
        {title}
      </h2>
      {children}
    </section>
  );
}

function ModeCard({ on, onClick, title, detail }: { on: boolean; onClick: () => void; title: string; detail: string }) {
  return (
    <button type="button" role="radio" aria-checked={on} onClick={onClick}
            className={cn("flex items-start gap-3 rounded-xl border p-3.5 text-left transition-colors",
                          on ? "border-brand-blue bg-tint-selected ring-1 ring-brand-blue" : "border-border-subtle bg-surface-card hover:border-border-control")}>
      <span aria-hidden className={cn("mt-0.5 flex size-5 shrink-0 items-center justify-center rounded-full border-2",
                                      on ? "border-brand-blue" : "border-border-control")}>
        {on && <span className="size-2.5 rounded-full bg-brand-blue" />}
      </span>
      <span className="flex flex-col gap-0.5">
        <span className="text-[15px] font-medium text-ink">{title}</span>
        <span className="text-[13px] leading-5 text-text-secondary">{detail}</span>
      </span>
    </button>
  );
}

function Label({ children }: { children: ReactNode }) {
  return <p className="m-0 text-[13.5px] font-medium text-text-secondary">{children}</p>;
}

/** Length chips; one or several picked, plus "Other" for any length from 10 to 240 minutes. */
function Lengths({ chosen, onPick, single }: { chosen: number[]; onPick: (minutes: number) => void; single?: boolean }) {
  const [other, setOther] = useState("");
  const [otherError, setOtherError] = useState("");
  const shown = [...new Set([...LENGTHS, ...chosen])].sort((a, b) => a - b);
  const add = () => {
    const minutes = Number(other);
    if (!Number.isInteger(minutes) || minutes < MIN_DURATION || minutes > MAX_DURATION) {
      return setOtherError(`Between ${MIN_DURATION} and ${MAX_DURATION} minutes`);
    }
    if (!chosen.includes(minutes)) onPick(minutes);
    setOther("");
    setOtherError("");
  };
  return (
    <div className="flex flex-col gap-2">
      <div role={single ? "radiogroup" : "group"} className="flex flex-wrap gap-2">
        {shown.map((m) => {
          const on = chosen.includes(m);
          return (
            <button key={m} type="button" role={single ? "radio" : "checkbox"} aria-checked={on} onClick={() => onPick(m)}
                    className={cn("h-10 rounded-pill border px-4 text-[14px] font-medium transition-colors",
                                  on ? "border-brand-blue bg-brand-blue text-white" : "border-border-control bg-surface-card text-ink hover:bg-surface-subtle")}>
              {formatDuration(m)}
            </button>
          );
        })}
        <form className="flex h-10 items-center gap-1 rounded-pill border border-dashed border-border-control pl-3.5 pr-1"
              onSubmit={(e) => { e.preventDefault(); add(); }}>
          <input value={other} inputMode="numeric" maxLength={3} placeholder="Other" aria-label="Other length, in minutes"
                 onChange={(e) => { setOther(e.target.value.replace(/\D/g, "")); setOtherError(""); }}
                 className="w-14 bg-transparent text-base text-ink outline-none placeholder:text-text-muted" />
          <span className="text-[13px] text-text-muted">min</span>
          <button type="submit" disabled={!other} className="h-8 rounded-pill px-2.5 text-[13px] font-medium text-brand-blue disabled:text-text-muted">Add</button>
        </form>
      </div>
      {otherError && <p className="caption m-0 text-danger-text">{otherError}</p>}
    </div>
  );
}

function MoneyInput({ currency, minor, onChange, suffix }: { currency: Currency; minor: number; onChange: (minor: number) => void; suffix?: string }) {
  return (
    <label className="flex h-input max-w-[280px] items-center gap-2 rounded-md border border-border-control bg-surface-card px-3.5 focus-within:border-ink">
      <span className="text-[16px] font-medium text-text-secondary">{SYMBOL[currency]}</span>
      <input inputMode="numeric" value={minor ? formatAmount(minor / 100, currency) : ""} aria-label="Amount"
             onChange={(e) => onChange(Number(e.target.value.replace(/\D/g, "") || 0) * 100)}
             className="min-w-0 flex-1 bg-transparent text-[17px] font-medium tabular-nums text-ink outline-none" />
      {suffix && <span className="text-[13px] text-text-muted">{suffix}</span>}
    </label>
  );
}

function messageOf(error: unknown): string {
  if (error instanceof ApiError) {
    if (error.code === "validation") {
      const reason = typeof error.extra.reason === "string" ? error.extra.reason : "";
      return reason || "Check the prices and lengths.";
    }
    return error.message;
  }
  return "We couldn't save your prices. Try again.";
}
