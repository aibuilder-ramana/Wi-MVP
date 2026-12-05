"use client";
// Consultations: lengths and prices. The suggestions and the currency come
// from the server (ExpertOut.pricing); the front converts minor units
// (paise/cents) in one place and never computes its own price curve.
import { useRouter } from "next/navigation";
import { useState } from "react";
import { Button, Callout, PriceRow, Screen, ScreenHeader, ScreenTitle, TrustNote } from "@/components/ui";
import { ApiError } from "@/lib/api/client";
import { patchExpert } from "@/lib/api/expert";
import type { Currency, OfferingIn } from "@/lib/api/types";
import { pathFor } from "@/lib/expert/routing";
import { setExpert } from "@/lib/expert/store";
import { useStepGuard } from "@/lib/expert/use-guard";
import { formatAmount, formatDuration, formatMoney } from "@/lib/onboarding/pricing";

type Draft = { duration_minutes: number; price_minor: number };

const stepMinor = (currency: Currency) => (currency === "INR" ? 5_000 : 500);

export default function Consultations() {
  const state = useStepGuard("consultations");
  const router = useRouter();
  const expert = state.expert;
  const [edited, setEdited] = useState<Draft[] | null>(null);
  const [error, setError] = useState("");
  const [saving, setSaving] = useState(false);

  const initial: Draft[] = expert
    ? expert.offerings.length > 0
      ? expert.offerings.map((o) => ({ duration_minutes: o.duration_minutes, price_minor: o.price_minor }))
      : expert.pricing.suggestions
          .filter((s) => s.duration_minutes === 30 || s.duration_minutes === 60)
          .map((s) => ({ duration_minutes: s.duration_minutes, price_minor: s.price_minor }))
    : [];
  const draft = edited ?? initial;

  if (state.status === "loading" || !expert) {
    return (
      <Screen header={<ScreenHeader label="Join Wi as an expert" progress={8 / 9} />}>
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
      header={<ScreenHeader label="Set your consultation fee" progress={8 / 9} />}
      footer={
        <Button
          disabled={total === 0 || saving}
          busy={saving}
          hint={total === 0 ? "Choose at least one length" : undefined}
          onClick={() => void save()}
        >
          Continue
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
          {suggestions.map((suggestion) => {
            const chosen = selected(suggestion.duration_minutes);
            const priceMinor = chosen?.price_minor ?? suggestion.price_minor;
            const step = stepMinor(currency);
            const rowError =
              chosen && (priceMinor <= 0 || priceMinor % step !== 0)
                ? `Use a multiple of ${formatMoney(step / 100, currency)}`
                : undefined;
            return (
              <PriceRow
                key={suggestion.duration_minutes}
                label={formatDuration(suggestion.duration_minutes)}
                checked={Boolean(chosen)}
                onCheckedChange={(on) => toggle(suggestion.duration_minutes, suggestion.price_minor, on)}
                currency={currency === "INR" ? "₹" : "$"}
                amount={priceMinor / 100}
                onAmountChange={(major) => setPrice(suggestion.duration_minutes, Math.round(major) * 100)}
                format={(major) => formatAmount(major, currency)}
                error={rowError}
              />
            );
          })}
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
