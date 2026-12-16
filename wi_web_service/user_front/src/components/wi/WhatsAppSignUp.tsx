"use client";
// Sign up or sign in with WhatsApp: the only way into Wi (owner, 2026-12-16).
// The number, then the 6-digit code Wi sends on WhatsApp (wi_web_service
// main.py /auth/otp/request and /auth/otp/verify). A visitor's free chat
// carries over into the account. Used inline in the chat, and as a dialog
// opened by the header buttons, the menu, or Wi's "Sign up with WhatsApp"
// button (openSignUp).
import { useEffect, useRef, useState, type FormEvent } from "react";
import { CloseIcon, Logo, Spinner, cn } from "@/components/ui";
import { COUNTRIES } from "@/lib/countries";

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

const RESEND_SECONDS = 30;
const CODE_LENGTH = 6;

/** 🇮🇳 from "IN". */
const flag = (iso: string) => String.fromCodePoint(...[...iso.toUpperCase()].map((c) => 0x1f1a5 + c.charCodeAt(0)));

/** "+91 83079 52536": the number as people read it. */
function readable(phone: string, dial: string): string {
  const rest = phone.replace(/\D/g, "").slice(dial.length);
  return `+${dial} ${rest.length === 10 ? `${rest.slice(0, 5)} ${rest.slice(5)}` : rest}`;
}

function WhatsAppGlyph({ size = 18 }: { size?: number }) {
  return (
    <svg width={size} height={size} viewBox="0 0 24 24" aria-hidden="true" fill="currentColor">
      <path d="M12.04 2C6.58 2 2.13 6.45 2.13 11.91c0 1.75.46 3.45 1.32 4.95L2.05 22l5.25-1.38a9.9 9.9 0 0 0 4.74 1.21h.01c5.46 0 9.91-4.45 9.91-9.91 0-2.65-1.03-5.14-2.9-7.01A9.82 9.82 0 0 0 12.04 2Zm5.8 14.13c-.24.68-1.41 1.3-1.95 1.35-.5.05-.96.24-3.24-.68-2.75-1.09-4.48-3.9-4.62-4.08-.13-.18-1.1-1.47-1.1-2.8 0-1.33.7-1.99.95-2.26.24-.27.53-.34.71-.34h.51c.16 0 .38-.06.6.46.23.54.77 1.87.84 2 .07.14.11.3.02.48-.09.18-.14.3-.27.46-.14.16-.29.36-.41.48-.14.14-.28.29-.12.56.16.27.71 1.17 1.52 1.9 1.05.93 1.93 1.22 2.2 1.36.27.13.43.11.59-.07.16-.18.68-.8.86-1.07.18-.27.36-.23.61-.14.25.09 1.58.75 1.85.88.27.14.45.2.52.32.07.11.07.66-.17 1.34Z" />
    </svg>
  );
}

const control = "h-12 rounded-xl border border-border-control bg-surface-card text-base text-ink outline-none transition-colors focus-within:border-ink focus:border-ink";
const primary = "inline-flex h-12 w-full items-center justify-center gap-2 rounded-xl bg-ink text-[15px] font-medium text-surface-card transition-opacity hover:opacity-90 disabled:opacity-60";

/** The number, then the code. Signed in: the page reloads on the chat, with the free chat kept. */
export function WhatsAppSignUp({ autoFocus = false }: { autoFocus?: boolean }) {
  const [country, setCountry] = useState(DEFAULT_COUNTRY);
  const picked = useRef(false);      // the person chose a country: no guess replaces it
  const [number, setNumber] = useState("");
  const [code, setCode] = useState("");
  const [step, setStep] = useState<"number" | "code">("number");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [wait, setWait] = useState(0);      // seconds until a new code may be asked for
  const codeRef = useRef<HTMLInputElement>(null);
  const dial = byIso.get(country) ?? "91";
  const phone = fullNumber(dial, number);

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

  useEffect(() => {
    if (wait <= 0) return;
    const timer = window.setTimeout(() => setWait((w) => w - 1), 1000);
    return () => window.clearTimeout(timer);
  }, [wait]);

  const sendCode = async (event?: FormEvent) => {
    event?.preventDefault();
    if (busy) return;
    if (number.replace(/\D/g, "").length < 6) {
      setError("Enter your WhatsApp number.");
      return;
    }
    setBusy(true);
    setError("");
    const sent = await post("/auth/otp/request", { phone_number: phone });
    setBusy(false);
    if (!sent.ok) return setError(sent.message);
    setCode("");
    setWait(RESEND_SECONDS);
    setStep("code");
  };

  const verify = async (value: string) => {
    if (busy || value.length !== CODE_LENGTH) return;
    setBusy(true);
    setError("");
    const done = await post("/auth/otp/verify", { phone_number: phone, code: value });
    if (!done.ok) {
      setBusy(false);
      setCode("");
      codeRef.current?.focus();
      return setError(done.message);
    }
    // Signed in: the chat opens again as the account (read once, with the free chat in it).
    // eslint-disable-next-line @next/next/no-location-assign-relative-destination -- a full load: the new session cookie
    window.location.assign("/");
  };

  const typeCode = (raw: string) => {
    const value = raw.replace(/\D/g, "").slice(0, CODE_LENGTH);
    setCode(value);
    if (value.length === CODE_LENGTH) void verify(value);     // no extra tap once all six are in
  };

  if (step === "number") {
    return (
      <form onSubmit={sendCode} className="flex flex-col gap-3" noValidate>
        <label htmlFor="wi-signup-number" className="text-[13px] font-medium text-ink">
          WhatsApp number
        </label>
        <div className={cn(control, "flex items-stretch overflow-hidden", error && "border-danger-text")}>
          {/* The flag and code show; the full country list opens on tap (a native select). */}
          <label className="relative flex shrink-0 items-center gap-1.5 border-r border-border-subtle pl-3.5 pr-2.5 text-[15px] text-ink">
            <span aria-hidden="true">{flag(country)}</span>
            <span>+{dial}</span>
            <svg width="10" height="10" viewBox="0 0 10 10" aria-hidden="true" className="text-text-muted"><path d="M2 3.5 5 6.5 8 3.5" fill="none" stroke="currentColor" strokeWidth="1.4" /></svg>
            <select aria-label="Country" value={country}
                    onChange={(e) => { picked.current = true; setCountry(e.target.value); }}
                    className="absolute inset-0 cursor-pointer opacity-0">
              {COUNTRIES.map(([name, iso, d]) => (
                <option key={iso} value={iso}>{name} (+{d})</option>
              ))}
            </select>
          </label>
          <input id="wi-signup-number" type="tel" inputMode="tel" autoComplete="tel-national" autoFocus={autoFocus}
                 value={number} onChange={(e) => { setNumber(e.target.value); setError(""); }}
                 placeholder="98765 43210" aria-invalid={!!error}
                 className="min-w-0 flex-1 bg-transparent px-3.5 text-[15px] tracking-wide text-ink outline-none placeholder:text-text-muted" />
        </div>
        {error && <p role="alert" className="m-0 text-[13px] text-danger-text">{error}</p>}
        <button type="submit" disabled={busy} className={primary}>
          {busy ? <Spinner size={16} /> : <><WhatsAppGlyph size={17} />Continue with WhatsApp</>}
        </button>
        <p className="m-0 text-center text-xs leading-[18px] text-text-muted">
          We&apos;ll send a 6-digit code to this number on WhatsApp.
        </p>
      </form>
    );
  }

  return (
    <div className="flex flex-col gap-3">
      <p className="m-0 text-[13px] leading-5 text-text-secondary">
        Enter the code we sent on WhatsApp to <span className="font-medium text-ink">{readable(phone, dial)}</span>.{" "}
        <button type="button" onClick={() => { setStep("number"); setError(""); }} className="font-medium text-ink underline underline-offset-2">
          Edit
        </button>
      </p>
      {/* One real input (paste and SMS/WhatsApp autofill work), drawn as six boxes. */}
      <label className="relative flex justify-between gap-2" onClick={() => codeRef.current?.focus()}>
        <span className="sr-only">6-digit code</span>
        <input ref={codeRef} inputMode="numeric" autoComplete="one-time-code" maxLength={CODE_LENGTH} value={code}
               onChange={(e) => typeCode(e.target.value)} disabled={busy} aria-invalid={!!error}
               className="absolute inset-0 opacity-0" />
        {Array.from({ length: CODE_LENGTH }, (_, i) => (
          <span key={i} aria-hidden="true"
                className={cn("flex h-12 flex-1 items-center justify-center rounded-xl border bg-surface-card text-lg font-semibold text-ink",
                              error ? "border-danger-text" : i === Math.min(code.length, CODE_LENGTH - 1) && !busy ? "border-ink" : "border-border-control")}>
            {code[i] ?? ""}
          </span>
        ))}
      </label>
      {error && <p role="alert" className="m-0 text-[13px] text-danger-text">{error}</p>}
      <button type="button" disabled={busy || code.length !== CODE_LENGTH} onClick={() => void verify(code)} className={primary}>
        {busy ? <Spinner size={16} /> : "Verify"}
      </button>
      <p className="m-0 text-center text-xs text-text-muted">
        {wait > 0 ? (
          <>Didn&apos;t get it? Send again in 0:{String(wait).padStart(2, "0")}</>
        ) : (
          <>Didn&apos;t get it? <button type="button" disabled={busy} onClick={() => void sendCode()} className="font-medium text-ink underline underline-offset-2">Send a new code</button></>
        )}
      </p>
    </div>
  );
}

/** By continuing: the legal line under every sign-up form. */
export function SignUpTerms() {
  return (
    <p className="m-0 text-center text-[11.5px] leading-[17px] text-text-muted">
      By continuing, you agree to Wi&apos;s{" "}
      <a href="https://getwi.app/terms.html" target="_blank" rel="noreferrer" className="text-text-secondary underline underline-offset-2">Terms</a>{" "}and{" "}
      <a href="https://getwi.app/privacy-policy.html" target="_blank" rel="noreferrer" className="text-text-secondary underline underline-offset-2">Privacy Policy</a>.
    </p>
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
    <div className="fixed inset-0 z-50 flex items-end justify-center bg-black/45 backdrop-blur-[2px] sm:items-center sm:p-4"
         onClick={() => setOpen(false)}>
      <div role="dialog" aria-modal="true" aria-labelledby="wi-signup-title" onClick={(e) => e.stopPropagation()}
           className="relative flex w-full max-w-[400px] flex-col gap-5 rounded-t-3xl bg-surface-card px-6 pb-6 pt-7 shadow-card sm:rounded-3xl sm:px-7">
        <button type="button" aria-label="Close" onClick={() => setOpen(false)}
                className="absolute right-3.5 top-3.5 flex size-8 items-center justify-center rounded-full text-text-muted hover:bg-surface-subtle hover:text-ink">
          <CloseIcon size={16} />
        </button>
        <div className="flex flex-col items-center gap-3 text-center">
          <Logo size={36} />
          <div className="flex flex-col gap-1">
            <h2 id="wi-signup-title" className="m-0 text-[20px] font-semibold leading-7 tracking-[-0.01em] text-ink">Continue to Wi</h2>
            <p className="m-0 text-[13.5px] leading-5 text-text-secondary">Sign up or sign in with your WhatsApp number.<br />Your conversation so far is kept.</p>
          </div>
        </div>
        <WhatsAppSignUp autoFocus />
        <SignUpTerms />
      </div>
    </div>
  );
}
