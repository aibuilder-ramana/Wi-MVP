// Consultation pricing helpers.
//
// The suggestion is a FIXED orientative rate per market, not market data and
// not AI (product decision, docs/ux/decisiones.md):
//   India ₹2,000 per hour · US $120 per hour.
// Shorter consultations cost more per minute (the expert still has to stop,
// prepare, switch context), longer ones a bit less. Same curve in both:
//   ₹ 15 min 700 · 30 min 1,200 · 45 min 1,600 · 1 hr 2,000 · 2 hr 3,350
//   $ 15 min 45  · 30 min 70    · 45 min 95    · 1 hr 120   · 2 hr 200
// The currency follows the expert's market (the login number: +91 / +1).
import { parsePhone, type CountryId } from "./phone";
import type { Currency, ExpertDraft } from "./types";

type CurrencyRules = {
  symbol: string;
  hourly: number;
  /** Suggestions round to this. */
  step: number;
  max: number;
  locale: string;
};

const currencies: Record<Currency, CurrencyRules> = {
  INR: { symbol: "₹", hourly: 2_000, step: 50, max: 100_000, locale: "en-IN" },
  USD: { symbol: "$", hourly: 120, step: 5, max: 2_000, locale: "en-US" },
};

const marketCurrency: Record<CountryId, Currency> = { in: "INR", us: "USD" };

/** INR for India (+91), USD for the US (+1). */
export const currencyOf = (d: ExpertDraft): Currency => marketCurrency[parsePhone(d.phone).country.id];

export const currencySymbol = (c: Currency) => currencies[c].symbol;
export const suggestedHourly = (c: Currency) => currencies[c].hourly;
export const maxPrice = (c: Currency) => currencies[c].max;

/** Always listed on the fee screen, ticked or not. */
export const PRESET_DURATIONS = [15, 30, 45, 60] as const;
/** Ticked on the first visit. */
export const DEFAULT_DURATIONS = [30, 60];
export const MIN_DURATION = 10;
export const MAX_DURATION = 240;

/** Half an hour is suggested at 60% of the hourly price (not 50%). */
const HALF_HOUR_SHARE = 0.6;
// price = hourly × (minutes / 60)^k, with k chosen so 30 min = 60% of the hour.
const CURVE = Math.log(HALF_HOUR_SHARE) / Math.log(0.5);

/** Suggested price for a duration, rounded to the currency's step (₹50 / $5). */
export function suggestedPrice(minutes: number, currency: Currency): number {
  const { hourly, step } = currencies[currency];
  if (minutes <= 0) return step;
  return Math.max(step, Math.round((hourly * (minutes / 60) ** CURVE) / step) * step);
}

const formatters = Object.fromEntries(
  Object.entries(currencies).map(([c, r]) => [
    c,
    new Intl.NumberFormat(r.locale, { style: "currency", currency: c, maximumFractionDigits: 0 }),
  ]),
) as Record<Currency, Intl.NumberFormat>;

/** ₹2,000 · ₹1,00,000 (Indian grouping) · $120 — no decimals. */
export const formatMoney = (amount: number, currency: Currency) => formatters[currency].format(amount);

/** The number alone, grouped for the currency (for inputs next to the symbol). */
export const formatAmount = (amount: number, currency: Currency) =>
  new Intl.NumberFormat(currencies[currency].locale, { maximumFractionDigits: 0 }).format(amount);

export const formatDuration = (minutes: number) =>
  minutes % 60 === 0 && minutes >= 60 ? `${minutes / 60} hr` : `${minutes} min`;

export function offeringError(o: { durationMinutes: number; price: number; currency: Currency }): string | null {
  if (!Number.isInteger(o.durationMinutes) || o.durationMinutes < MIN_DURATION || o.durationMinutes > MAX_DURATION)
    return `Choose between ${MIN_DURATION} and ${MAX_DURATION} minutes`;
  if (!Number.isInteger(o.price) || o.price <= 0) return `Enter a price above ${formatMoney(0, o.currency)}`;
  const max = maxPrice(o.currency);
  if (o.price > max) return `Enter a price up to ${formatMoney(max, o.currency)}`;
  return null;
}
