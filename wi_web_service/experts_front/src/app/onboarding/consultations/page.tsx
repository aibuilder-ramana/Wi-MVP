"use client";
// Consultations: lengths and prices. The suggestions and the currency come
// from the server (ExpertOut.pricing); the front converts minor units
// (paise/cents) in one place. The suggested lengths are always listed, plus any
// other length the expert added ("Add other length", 10-240 min like the API).
// A new length starts at the same curve the server uses for its suggestions
// (wi_expert/expert_onboarding/rules.py::suggested_price_minor), from the
// server's hourly rate: only a starting point the expert edits.
import { useRouter } from "next/navigation";
import { useState } from "react";
import { AddField, Button, Callout, PriceRow, Screen, ScreenHeader, ScreenTitle, TextAction, TrustNote } from "@/components/ui";
import { ApiError } from "@/lib/api/client";
import { patchExpert } from "@/lib/api/expert";
import type { Currency, OfferingIn } from "@/lib/api/types";
import { pathFor } from "@/lib/expert/routing";
import { setExpert } from "@/lib/expert/store";
import { useStepGuard } from "@/lib/expert/use-guard";
import { progressFor } from "@/lib/onboarding/steps";
import { formatAmount, formatDuration, formatMoney, MAX_DURATION, MIN_DURATION } from "@/lib/onboarding/pricing";

type Draft = { duration_minutes: number; price_minor: number };

const stepMinor = (currency: Currency) => (currency === "INR" ? 5_000 : 500);
// Half an hour at 60% of the hour, like the server: price = hourly × (minutes / 60)^CURVE.
const CURVE = Math.log(0.6) / Math.log(0.5);

export default function Consultations() {
  const state = useStepGuard("consultations");
  const progress = progressFor("consultations", state.expert?.features);
  const router = useRouter();
  const expert = state.expert;
  const [edited, setEdited] = useState<Draft[] | null>(null);
  const [error, setError] = useState("");
  const [saving, setSaving] = useState(false);
  const [addingOther, setAddingOther] = useState(false);
  const [otherError, setOtherError] = useState("");

  const initial: Draft[] = expert
    ? expert.offerings.length > 0
      ? expert.offerings.map((o) => ({ duration_minutes: o.duration_minutes, price_minor: o.price_minor }))
      : expert.pricing.suggestions
          .filter((s) => s.duration_minutes === 30 || s.duration_minutes === 60)
          .map((s) => ({ duration_minutes: s.duration_minutes, price_minor: s.price_minor }))
    : [];
  const draft = edited ?? initial;

  // Opened again after sign-up (the dashboard's "Set your consultation prices"): an app page.
  const editing = Boolean(expert && expert.lifecycle !== "onboarding");
  const back = () => router.push("/me");

  if (state.status === "loading" || !expert) {
    return (
      <Screen header={editing ? <ScreenHeader label="Your prices" logo={false} onBack={back} backLabel="Back to Profile" /> : <ScreenHeader label="Join Wi as an expert" progress={progress} />}>
        <div className="flex flex-1 items-center justify-center">
          <span className="body text-text-secondary">Loading…</span>
        </div>
      </Screen>
    );
  }

  const currency = expert.pricing.currency;
  const suggestions = expert.pricing.suggestions;
  const selected = (duration: number) => draft.find((d) => d.duration_minutes === duration);
  const total = draft.length;
  const step = stepMinor(currency);
  const suggestedFor = (duration: number) =>
    suggestions.find((s) => s.duration_minutes === duration)?.price_minor ??
    Math.max(step, Math.round((expert.pricing.hourly_minor * (duration / 60) ** CURVE) / step) * step);
  // Every suggested length (ticked or not), plus the expert's own ones (also the ones saved before).
  const durations = [...new Set([...suggestions.map((s) => s.duration_minutes), ...draft.map((d) => d.duration_minutes)])].sort(
    (a, b) => a - b,
  );

  function toggle(duration: number, priceMinor: number, on: boolean) {
    const current = edited ?? initial;
    setEdited(
      on
        ? [...current, { duration_minutes: duration, price_minor: priceMinor }].sort((a, b) => a.duration_minutes - b.duration_minutes)
        : current.filter((d) => d.duration_minutes !== duration),
    );
  }

  function setPrice(duration: number, priceMinor: number) {
    const current = edited ?? initial;
    setEdited(current.map((d) => (d.duration_minutes === duration ? { ...d, price_minor: priceMinor } : d)));
  }

  function addOther(text: string): boolean {
    const minutes = Number(text);
    if (!Number.isInteger(minutes) || minutes < MIN_DURATION || minutes > MAX_DURATION) {
      setOtherError(`Choose between ${MIN_DURATION} and ${MAX_DURATION} minutes`);
      return false;
    }
    if (selected(minutes)) {
      setOtherError(`You already offer ${formatDuration(minutes)}`);
      return false;
    }
    toggle(minutes, suggestedFor(minutes), true);
    setAddingOther(false);
    setOtherError("");
    return true;
  }

  async function save() {
    setSaving(true);
    setError("");
    try {
      const offerings: OfferingIn[] = draft.map((d) => ({
        duration_minutes: d.duration_minutes,
        price_minor: d.price_minor,
        currency,
      }));
      const updated = await patchExpert({ offerings });
      setExpert(updated);
      router.replace(pathFor(updated));
    } catch (err) {
      // Keep the local draft so the expert can fix the offending row.
      setError(messageOf(err));
    } finally {
      setSaving(false);
    }
  }

  return (
    <Screen
      header={editing ? <ScreenHeader label="Your prices" logo={false} onBack={back} backLabel="Back to Profile" /> : <ScreenHeader label="Set your consultation fee" progress={progress} />}
      footer={
        <Button
          disabled={total === 0 || saving}
          busy={saving}
          hint={total === 0 ? "Choose at least one length" : undefined}
          onClick={() => void save()}
        >
          {editing ? "Save" : "Continue"}
        </Button>
      }
    >
      <ScreenTitle
        title="What do you charge?"
        intro={`Wi suggests ${formatMoney(expert.pricing.hourly_minor / 100, currency)} per hour to start. Tick the lengths you offer and tap a price to change it.`}
      />

      <section
        aria-label="Your consultations"
        className="flex flex-col rounded-xl border border-border-subtle bg-surface-card px-4 pt-3.5 pb-2"
      >
        <div className="flex items-center justify-between gap-3 pb-1">
          <p className="type-overline m-0 uppercase text-text-muted">Your consultations</p>
          <p className="caption m-0 text-text-muted">{total === 0 ? "None yet" : `${total} offered`}</p>
        </div>
        <div className="flex flex-col divide-y divide-border-subtle">
          {durations.map((duration) => {
            const chosen = selected(duration);
            const priceMinor = chosen?.price_minor ?? suggestedFor(duration);
            const rowError =
              chosen && (priceMinor <= 0 || priceMinor % step !== 0)
                ? `Use a multiple of ${formatMoney(step / 100, currency)}`
                : undefined;
            return (
              <PriceRow
                key={duration}
                label={formatDuration(duration)}
                checked={Boolean(chosen)}
                onCheckedChange={(on) => toggle(duration, suggestedFor(duration), on)}
                currency={currency === "INR" ? "₹" : "$"}
                amount={priceMinor / 100}
                onAmountChange={(major) => setPrice(duration, Math.round(major) * 100)}
                format={(major) => formatAmount(major, currency)}
                error={rowError}
              />
            );
          })}
        </div>
        <div className="border-t border-border-subtle py-2">
          {addingOther ? (
            <div className="flex flex-col gap-1.5 py-1">
              <AddField
                placeholder="Other length, in minutes"
                inputMode="numeric"
                minLength={2}
                maxLength={3}
                autoFocus
                onAdd={addOther}
                onCancel={() => {
                  setAddingOther(false);
                  setOtherError("");
                }}
              />
              {otherError && <p className="error-text m-0 text-danger-text">{otherError}</p>}
            </div>
          ) : (
            <TextAction className="-ml-1 min-h-touch" onClick={() => setAddingOther(true)}>
              Add other length
            </TextAction>
          )}
        </div>
      </section>

      <TrustNote>Customers see these prices before booking. You can change them any time.</TrustNote>
      {error && <Callout variant="consent">{error}</Callout>}
    </Screen>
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
