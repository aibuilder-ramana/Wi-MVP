"use client";
// Sign up or sign in with WhatsApp: the only way into Wi (owner, 2026-12-16).
// The number, then the 6-digit code Wi sends on WhatsApp (wi_web_service
// main.py /auth/otp/request and /auth/otp/verify). A visitor's free chat
// carries over into the account. Used inline in the chat, and as a dialog
// opened by the header buttons, the menu, or Wi's "Sign up with WhatsApp"
// button (openSignUp).
import { useEffect, useRef, useState, type FormEvent } from "react";
import { CloseIcon, Spinner, cn } from "@/components/ui";
import { COUNTRIES } from "@/lib/countries";
import { buttonPrimary } from "./parts";

const OPEN_EVENT = "wi:signup";
/** Wi's sign-up button (wi_super_root sign_up_tool.py) and its link. */
export const SIGN_UP_BUTTON_ID = "signup:whatsapp";
const SIGN_UP_PARAM = "signup";

/** Opens the sign-up dialog (WiShell mounts it). */
export function openSignUp(): void {
  window.dispatchEvent(new Event(OPEN_EVENT));
}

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

type Detail = { detail?: unknown };

async function post(path: string, body: unknown): Promise<{ ok: boolean; message: string }> {
  // Not apiFetch: a wrong code is a 401 here, which must not send the browser to /login.
  try {
    const response = await fetch(path, {
      method: "POST", credentials: "same-origin",
      headers: { "Content-Type": "application/json" }, body: JSON.stringify(body),
    });
    if (response.ok) return { ok: true, message: "" };
    const data = (await response.json().catch(() => null)) as Detail | null;
    const detail = typeof data?.detail === "string" ? data.detail : "";
    if (response.status === 429) return { ok: false, message: detail || "Too many tries. Please wait a few minutes." };
    if (response.status === 401) return { ok: false, message: detail || "That code isn't right. Check WhatsApp and try again." };
    if (response.status === 400) return { ok: false, message: "Please enter a valid WhatsApp number." };
    return { ok: false, message: detail || "Something went wrong. Please try again." };
  } catch {
    return { ok: false, message: "No connection. Please try again." };
  }
}

const field =
  "h-11 rounded-md border border-border-control bg-surface-card px-3 text-base text-ink outline-none focus:border-text-muted sm:text-sm";

/** The number, then the code. Signed in: the page reloads on the chat, with the free chat kept. */
export function WhatsAppSignUp({ autoFocus = false }: { autoFocus?: boolean }) {
  const [country, setCountry] = useState(DEFAULT_COUNTRY);
  const picked = useRef(false);      // the person chose a country: no guess replaces it
  const [number, setNumber] = useState("");
  const [code, setCode] = useState("");
  const [step, setStep] = useState<"number" | "code">("number");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const codeRef = useRef<HTMLInputElement>(null);
  const phone = fullNumber(byIso.get(country) ?? "91", number);

  // The country code is detected: the browser's region at once, then the IP's country.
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

  useEffect(() => {
    if (step === "code") codeRef.current?.focus();
  }, [step]);

  const sendCode = async (event?: FormEvent) => {
    event?.preventDefault();
    if (busy || number.replace(/\D/g, "").length < 6) {
      setError("Please enter your WhatsApp number.");
      return;
    }
    setBusy(true);
    setError("");
    const sent = await post("/auth/otp/request", { phone_number: phone });
    setBusy(false);
    if (!sent.ok) return setError(sent.message);
    setCode("");
    setStep("code");
  };

  const verify = async (event?: FormEvent) => {
    event?.preventDefault();
    if (busy || code.replace(/\D/g, "").length !== 6) {
      setError("Enter the 6-digit code from WhatsApp.");
      return;
    }
    setBusy(true);
    setError("");
    const done = await post("/auth/otp/verify", { phone_number: phone, code: code.replace(/\D/g, "") });
    if (!done.ok) {
      setBusy(false);
      return setError(done.message);
    }
    // Signed in: the chat opens again as the account (read once, with the free chat in it).
    // eslint-disable-next-line @next/next/no-location-assign-relative-destination -- a full load: the new session cookie
    window.location.assign("/");
  };

  return step === "number" ? (
    <form onSubmit={sendCode} className="flex flex-col gap-2.5">
      <label htmlFor="wi-signup-number" className="caption text-text-secondary">
        Your WhatsApp number
      </label>
      <div className="flex gap-2">
        <select aria-label="Country code" value={country}
                onChange={(e) => { picked.current = true; setCountry(e.target.value); }}
                className={cn(field, "w-[104px] shrink-0 pr-1")}>
          {COUNTRIES.map(([name, iso, dial]) => (
            <option key={iso} value={iso}>+{dial} {name}</option>
          ))}
        </select>
        <input id="wi-signup-number" type="tel" inputMode="tel" autoComplete="tel-national" autoFocus={autoFocus}
               value={number} onChange={(e) => setNumber(e.target.value)} placeholder="98765 43210"
               className={cn(field, "min-w-0 flex-1")} />
      </div>
      {error && <p role="alert" className="caption m-0 text-danger-text">{error}</p>}
      <button type="submit" disabled={busy} className={cn(buttonPrimary, "h-11 justify-center")}>
        {busy ? <Spinner size={16} /> : "Send code on WhatsApp"}
      </button>
      <p className="caption m-0 text-text-muted">New or returning, it&apos;s the same. We&apos;ll send a code to this number on WhatsApp.</p>
    </form>
  ) : (
    <form onSubmit={verify} className="flex flex-col gap-2.5">
      <label htmlFor="wi-signup-code" className="caption text-text-secondary">
        Code sent on WhatsApp to {phone}
      </label>
      <input id="wi-signup-code" ref={codeRef} inputMode="numeric" autoComplete="one-time-code" maxLength={6}
             value={code} onChange={(e) => setCode(e.target.value.replace(/\D/g, ""))} placeholder="6-digit code"
             className={cn(field, "tracking-[0.3em]")} />
      {error && <p role="alert" className="caption m-0 text-danger-text">{error}</p>}
      <button type="submit" disabled={busy} className={cn(buttonPrimary, "h-11 justify-center")}>
        {busy ? <Spinner size={16} /> : "Continue"}
      </button>
      <div className="caption flex gap-4 text-text-muted">
        <button type="button" onClick={() => { setStep("number"); setError(""); }} className="underline">
          Change number
        </button>
        <button type="button" disabled={busy} onClick={() => void sendCode()} className="underline">
          Send a new code
        </button>
      </div>
    </form>
  );
}

/** The sign-up dialog, opened by openSignUp() or a page address with ?signup. */
export function SignUpDialog() {
  const [open, setOpen] = useState(false);
  useEffect(() => {
    const show = () => setOpen(true);
    window.addEventListener(OPEN_EVENT, show);
    const url = new URL(window.location.href);
    if (url.searchParams.has(SIGN_UP_PARAM)) {
      url.searchParams.delete(SIGN_UP_PARAM);
      window.history.replaceState(null, "", url.pathname + url.search + url.hash);
      const timer = window.setTimeout(show, 0);
      return () => {
        window.clearTimeout(timer);
        window.removeEventListener(OPEN_EVENT, show);
      };
    }
    return () => window.removeEventListener(OPEN_EVENT, show);
  }, []);
  useEffect(() => {
    if (!open) return;
    const onKey = (e: KeyboardEvent) => e.key === "Escape" && setOpen(false);
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [open]);
  if (!open) return null;
  return (
    <div className="fixed inset-0 z-50 flex items-end justify-center bg-black/40 p-0 sm:items-center sm:p-4"
         onClick={() => setOpen(false)}>
      <div role="dialog" aria-modal="true" aria-labelledby="wi-signup-title" onClick={(e) => e.stopPropagation()}
           className="flex w-full max-w-[420px] flex-col gap-4 rounded-t-2xl bg-surface-card p-5 shadow-card sm:rounded-2xl">
        <div className="flex items-start gap-3">
          <div className="flex flex-1 flex-col gap-1">
            <h2 id="wi-signup-title" className="h3 m-0 text-[17px]">Sign up or sign in</h2>
            <p className="caption m-0 text-text-secondary">Free. Your chat so far stays with you.</p>
          </div>
          <button type="button" aria-label="Close" onClick={() => setOpen(false)}
                  className="flex size-8 items-center justify-center rounded-md text-text-secondary hover:bg-surface-subtle">
            <CloseIcon size={16} />
          </button>
        </div>
        <WhatsAppSignUp autoFocus />
      </div>
    </div>
  );
}
