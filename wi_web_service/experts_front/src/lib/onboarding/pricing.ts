// Consultation price and length formatting. The suggested prices and the
// currency come from the server (ExpertOut.pricing); this only formats them.
import type { Currency } from "@/lib/api/types";

const LOCALE: Record<Currency, string> = { INR: "en-IN", USD: "en-US" };

export const MIN_DURATION = 10;
export const MAX_DURATION = 240;

const formatters = Object.fromEntries(
  (Object.keys(LOCALE) as Currency[]).map((c) => [
    c,
    new Intl.NumberFormat(LOCALE[c], { style: "currency", currency: c, maximumFractionDigits: 0 }),
  ]),
) as Record<Currency, Intl.NumberFormat>;

/** ₹2,000 · ₹1,00,000 (Indian grouping) · $120 — no decimals. */
export const formatMoney = (amount: number, currency: Currency) => formatters[currency].format(amount);

/** The number alone, grouped for the currency (for inputs next to the symbol). */
export const formatAmount = (amount: number, currency: Currency) =>
  new Intl.NumberFormat(LOCALE[currency], { maximumFractionDigits: 0 }).format(amount);

export const formatDuration = (minutes: number) =>
  minutes % 60 === 0 && minutes >= 60 ? `${minutes / 60} hr` : `${minutes} min`;
