"use client";
// The WhatsApp number field shared by the user sign-up (WhatsAppSignUp) and
// the expert sign-up (app/expert/join): one field with the detected
// country's flag and code (the full list behind it) and the number.
import { useEffect, useRef, useState } from "react";
import { cn } from "@/components/ui";
import { COUNTRIES } from "@/lib/countries";

// Keyed by country, not dial code: the US, Canada and the Bahamas are all +1.
const byIso = new Map(COUNTRIES.map(([, iso, dial]) => [iso, dial]));
const DEFAULT_COUNTRY = "IN";

/** A first guess before ipwho.is answers: the browser's region ("en-IN" is India). */
function countryFromBrowser(): string {
  for (const tag of navigator.languages ?? [navigator.language]) {
    const region = tag?.split("-")[1]?.toUpperCase();
    if (region && byIso.has(region)) return region;
  }
  return DEFAULT_COUNTRY;
}

/** The visitor's country from their IP address (ipwho.is, as the old sign-in page;
 * the privacy policy names it). Null on any failure: the guess stays. */
async function countryFromIp(): Promise<string | null> {
  try {
    const response = await fetch("https://ipwho.is/", { credentials: "omit" });
    const data = (await response.json()) as { success?: boolean; country_code?: string };
    return data.success === false || !data.country_code || !byIso.has(data.country_code) ? null : data.country_code;
  } catch {
    return null;
  }
}

/** The whole number: a pasted "+44 7700 900123" keeps its own code; else the picked one. */
export function fullNumber(dial: string, typed: string): string {
  const digits = typed.replace(/\D/g, "");
  if (typed.trim().startsWith("+") || typed.trim().startsWith("00")) return `+${digits.replace(/^00/, "")}`;
  return `+${dial}${digits.replace(/^0+/, "")}`;
}

/** 🇮🇳 from "IN". */
const flag = (iso: string) => String.fromCodePoint(...[...iso.toUpperCase()].map((c) => 0x1f1a5 + c.charCodeAt(0)));

/** "+91 83079 52536": the number as people read it. */
export function readable(phone: string, dial: string): string {
  const rest = phone.replace(/\D/g, "").slice(dial.length);
  return `+${dial} ${rest.length === 10 ? `${rest.slice(0, 5)} ${rest.slice(5)}` : rest}`;
}

export function WhatsAppGlyph({ size = 18 }: { size?: number }) {
  return (
    <svg width={size} height={size} viewBox="0 0 24 24" aria-hidden="true" fill="currentColor">
      <path d="M12.04 2C6.58 2 2.13 6.45 2.13 11.91c0 1.75.46 3.45 1.32 4.95L2.05 22l5.25-1.38a9.9 9.9 0 0 0 4.74 1.21h.01c5.46 0 9.91-4.45 9.91-9.91 0-2.65-1.03-5.14-2.9-7.01A9.82 9.82 0 0 0 12.04 2Zm5.8 14.13c-.24.68-1.41 1.3-1.95 1.35-.5.05-.96.24-3.24-.68-2.75-1.09-4.48-3.9-4.62-4.08-.13-.18-1.1-1.47-1.1-2.8 0-1.33.7-1.99.95-2.26.24-.27.53-.34.71-.34h.51c.16 0 .38-.06.6.46.23.54.77 1.87.84 2 .07.14.11.3.02.48-.09.18-.14.3-.27.46-.14.16-.29.36-.41.48-.14.14-.28.29-.12.56.16.27.71 1.17 1.52 1.9 1.05.93 1.93 1.22 2.2 1.36.27.13.43.11.59-.07.16-.18.68-.8.86-1.07.18-.27.36-.23.61-.14.25.09 1.58.75 1.85.88.27.14.45.2.52.32.07.11.07.66-.17 1.34Z" />
    </svg>
  );
}

export const control = "h-input rounded-md border border-border-control bg-surface-card text-base text-ink outline-none transition-colors focus-within:border-ink focus:border-ink";
// Blue = action (the user app's one accent, globals.css "The calm look").
export const primary = "inline-flex h-button w-full items-center justify-center gap-2 rounded-lg bg-brand-blue px-5 text-sm font-semibold text-white transition-colors hover:bg-brand-blue-hover disabled:cursor-not-allowed disabled:bg-surface-sunk disabled:text-text-muted";

/** The number being typed and its country, detected: the browser's region at
 * once, then the IP's country, unless the person picks one. */
export function usePhone() {
  const [country, setCountry] = useState(DEFAULT_COUNTRY);
  const picked = useRef(false);
  const [number, setNumber] = useState("");
  useEffect(() => {
    let live = true;
    const guess = countryFromBrowser();
    const first = window.setTimeout(() => live && !picked.current && setCountry(guess), 0);
    void countryFromIp().then((iso) => {
      if (live && iso && !picked.current) setCountry(iso);
    });
    return () => {
      live = false;
      window.clearTimeout(first);
    };
  }, []);
  const dial = byIso.get(country) ?? "91";
  return {
    country, dial, number, setNumber,
    pick: (iso: string) => { picked.current = true; setCountry(iso); },
    phone: fullNumber(dial, number),
    enough: number.replace(/\D/g, "").length >= 6,
  };
}

export type Phone = ReturnType<typeof usePhone>;

/** The field: flag + code (a native select over it) | the number. */
export function PhoneInput({ phone, id, autoFocus, invalid, onEdit }: {
  phone: Phone; id: string; autoFocus?: boolean; invalid?: boolean; onEdit?: () => void;
}) {
  return (
    <div className={cn(control, "flex items-stretch overflow-hidden", invalid && "border-danger-text")}>
      <label className="relative flex shrink-0 items-center gap-1.5 border-r border-border-subtle pl-3.5 pr-2.5 text-[15px] text-ink">
        <span aria-hidden="true">{flag(phone.country)}</span>
        <span>+{phone.dial}</span>
        <svg width="10" height="10" viewBox="0 0 10 10" aria-hidden="true" className="text-text-muted"><path d="M2 3.5 5 6.5 8 3.5" fill="none" stroke="currentColor" strokeWidth="1.4" /></svg>
        <select aria-label="Country" value={phone.country} onChange={(e) => phone.pick(e.target.value)}
                className="absolute inset-0 cursor-pointer opacity-0">
          {COUNTRIES.map(([name, iso, d]) => (
            <option key={iso} value={iso}>{name} (+{d})</option>
          ))}
        </select>
      </label>
      <input id={id} type="tel" inputMode="tel" autoComplete="tel-national" autoFocus={autoFocus}
             value={phone.number} onChange={(e) => { phone.setNumber(e.target.value); onEdit?.(); }}
             placeholder="98765 43210" aria-invalid={invalid}
             className="min-w-0 flex-1 bg-transparent px-3.5 text-base tracking-wide text-ink outline-none placeholder:text-text-muted" />
    </div>
  );
}
