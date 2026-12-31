"use client";
// Sign up or sign in with WhatsApp: the only way into Wi (owner, 2026-12-16).
// The number, then either a sign-in link Wi sends on WhatsApp (owner, 2026-12-31;
// auth/link_signin.py, when /auth/methods says so) or the 6-digit code
// (/auth/otp/request and /auth/otp/verify). A visitor's free chat
// carries over into the account. Used inline in the chat, and as a dialog
// opened by the header buttons, the menu, or Wi's "Sign up with WhatsApp"
// button (openSignUp).
import { useEffect, useRef, useState, type FormEvent } from "react";
import { CloseIcon, Logo, Spinner, cn } from "@/components/ui";
import { draftForSignIn } from "@/lib/expertDraft";
import { useDialog } from "@/lib/useDialog";
import { useChatter } from "./ChatterContext";
import { PhoneInput, WhatsAppGlyph, primary, readable, usePhone } from "./PhoneField";

const OPEN_EVENT = "wi:signup";
/** Wi's sign-up button (wi_super_root sign_up_tool.py) and its link. */
export const SIGN_UP_BUTTON_ID = "signup:whatsapp";
const SIGN_UP_PARAM = "signup";

/** Opens the sign-up dialog (WiShell mounts it). */
export function openSignUp(): void {
  window.dispatchEvent(new Event(OPEN_EVENT));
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
// While "Check WhatsApp" is on screen: has the link been opened (here or on the phone)?
const LINK_CHECK_MS = 4000;
const LINK_MINUTES = 10;

type Method = "link" | "code";

/** Which way in the server offers; the code if it can't say. */
async function signInMethod(): Promise<Method> {
  try {
    const response = await fetch("/auth/methods", { credentials: "same-origin" });
    const data = (await response.json()) as { link?: boolean };
    return response.ok && data.link ? "link" : "code";
  } catch {
    return "code";
  }
}

/** The number, then the code. Signed in: the page reloads on the chat, with the free chat kept -
 *  or, with `onSignedIn` (expert sign-up), the page carries on in place with the new session. */
export function WhatsAppSignUp({ autoFocus = false, onSignedIn }: {
  autoFocus?: boolean;
  onSignedIn?: (phone: string) => void;
}) {
  const { refresh } = useChatter();
  const phoneField = usePhone();
  const { dial, phone, number } = phoneField;
  const [code, setCode] = useState("");
  const [step, setStep] = useState<"number" | "code" | "link">("number");
  const [method, setMethod] = useState<Method>("code");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [wait, setWait] = useState(0);      // seconds until a new code may be asked for
  const codeRef = useRef<HTMLInputElement>(null);

  useEffect(() => {
    void signInMethod().then(setMethod);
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
    const sent = await post(method === "link" ? "/auth/link/request" : "/auth/otp/request", { phone_number: phone });
    setBusy(false);
    if (!sent.ok) return setError(sent.message);
    setCode("");
    setWait(RESEND_SECONDS);
    setStep(method === "link" ? "link" : "code");
  };

  /** Signed in (by the code, or the link opened here or on another device). */
  const finish = () => {
    if (onSignedIn) {
      setBusy(false);
      // No page load here, so the menu and header learn they are signed in now (owner, 2026-12-20:
      // the "free messages left - Sign up" box stayed after an expert verified their number).
      refresh();
      onSignedIn(readable(phone, dial));
      return;
    }
    // Signed in: the chat opens again as the account (read once, with the free chat in it),
    // or the expert's public page they came from (?next=/@...).
    window.location.assign(nextAfterSignUp());   // a full load: the new session cookie
  };

  // "Check WhatsApp": every few seconds while the page is in view, until the link is opened or expires.
  useEffect(() => {
    if (step !== "link") return;
    const until = Date.now() + LINK_MINUTES * 60_000;
    let live = true;
    const timer = window.setInterval(async () => {
      if (document.visibilityState !== "visible") return;
      if (Date.now() > until) {
        window.clearInterval(timer);
        if (live) setError("The link expired. Send a new one.");
        return;
      }
      try {
        const response = await fetch("/auth/link/status", { method: "POST", credentials: "same-origin" });
        const data = (await response.json()) as { status?: string };
        if (!live) return;
        if (data.status === "signed_in") {
          window.clearInterval(timer);
          finish();
        } else if (data.status === "expired") {
          window.clearInterval(timer);
          setError("The link expired. Send a new one.");
        }
      } catch { /* no connection for a moment: the next check tries again */ }
    }, LINK_CHECK_MS);
    return () => {
      live = false;
      window.clearInterval(timer);
    };
    // finish reads the latest props; re-running on them would restart the wait.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [step]);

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
    finish();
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
        <PhoneInput phone={phoneField} id="wi-signup-number" autoFocus={autoFocus} invalid={!!error} onEdit={() => setError("")} />
        {error && <p role="alert" className="m-0 text-[13px] text-danger-text">{error}</p>}
        <button type="submit" disabled={busy} className={primary}>
          {busy ? <Spinner size={16} /> : <><WhatsAppGlyph size={17} />Continue with WhatsApp</>}
        </button>
        <p className="m-0 text-center text-xs leading-[18px] text-text-muted">
          {method === "link" ? "We'll send a sign-in link to this number on WhatsApp."
            : "We'll send a 6-digit code to this number on WhatsApp."}
        </p>
      </form>
    );
  }

  if (step === "link") {
    return (
      <div className="flex flex-col gap-3">
        <div className="flex flex-col items-center gap-2 rounded-2xl bg-surface-subtle px-4 py-5 text-center">
          <WhatsAppGlyph size={26} />
          <p className="m-0 text-[15px] font-medium text-ink">Check WhatsApp</p>
          <p className="m-0 text-[13px] leading-5 text-text-secondary">
            We sent a sign-in link to <span className="font-medium text-ink">{readable(phone, dial)}</span>.
            Tap it to continue, here or on your phone.
          </p>
          {!error && <p className="m-0 flex items-center gap-1.5 text-xs text-text-muted"><Spinner size={12} />Waiting for you to tap it</p>}
        </div>
        {error && <p role="alert" className="m-0 text-[13px] text-danger-text">{error}</p>}
        <p className="m-0 text-center text-xs text-text-muted">
          {wait > 0 && !error ? (
            <>Didn&apos;t get it? Send again in 0:{String(wait).padStart(2, "0")}</>
          ) : (
            <>Didn&apos;t get it? <button type="button" disabled={busy} onClick={() => { setError(""); void sendCode(); }} className="font-medium text-ink underline underline-offset-2">Send a new link</button></>
          )}
          {" · "}
          <button type="button" onClick={() => { setStep("number"); setError(""); }} className="font-medium text-ink underline underline-offset-2">
            Change number
          </button>
        </p>
      </div>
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

/** Where to go once signed in: the expert app page that sent them here (?next=/experts/...),
 *  or the chat with an expert their public page's Chat / Book a consultation asked for
 *  (?next=/expert-chat?expert=<page name>[&book=1]), else the chat with Wi.
 *  Only these paths of this site: never another site, never `//` or `..`. */
export function nextAfterSignUp(): string {
  const next = new URLSearchParams(window.location.search).get("next") ?? "";
  const expertApp = /^\/experts\/[A-Za-z0-9@/_?=&%.-]*$/.test(next);
  const expertChat = /^\/expert-chat\?expert=[A-Za-z0-9_%.-]+(&book=1)?$/.test(next);
  const safe = (expertApp || expertChat) && !next.includes("//") && !next.includes("..");
  return safe ? next : "/";
}

/** Closed without signing up: back to the page that sent them (an expert's public page). */
function pageBeforeSignUp(next: string): string {
  const chat = /^\/expert-chat\?expert=([A-Za-z0-9_%.-]+)/.exec(next);
  return chat ? `/@${chat[1]}` : next.replace(/\?do=.*$/, "");
}

/** The sign-up dialog, opened by openSignUp() or a page address with ?signup. */
export function SignUpDialog() {
  const [open, setOpenState] = useState(false);
  const dialog = useRef<HTMLDivElement>(null);
  // Focus on the number field; Tab stays in the box; focus back afterwards (owner, 2026-12-20).
  useDialog(dialog, open, () => dialog.current?.querySelector<HTMLElement>("input:not([type=hidden])") ?? null);
  // Closed without signing up while an expert's page sent them here: back to that page.
  const setOpen = (value: boolean) => {
    const next = value ? "/" : nextAfterSignUp();
    if (!value && next !== "/") {
      window.location.replace(pageBeforeSignUp(next));
      return;
    }
    setOpenState(value);
  };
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
  const asking = nextAfterSignUp().startsWith("/expert-chat?") ? draftForSignIn() : null;
  return (
    <div className="fixed inset-0 z-50 flex items-end justify-center bg-black/45 backdrop-blur-[2px] sm:items-center sm:p-4"
         onClick={() => setOpen(false)}>
      <div ref={dialog} role="dialog" aria-modal="true" aria-labelledby="wi-signup-title" onClick={(e) => e.stopPropagation()}
           className="relative flex w-full max-w-[400px] flex-col gap-5 rounded-t-3xl bg-surface-card px-6 pb-6 pt-7 shadow-card sm:rounded-3xl sm:px-7">
        <button type="button" aria-label="Close" onClick={() => setOpen(false)}
                className="absolute right-3.5 top-3.5 flex size-8 items-center justify-center rounded-full text-text-muted hover:bg-surface-subtle hover:text-ink">
          <CloseIcon size={16} />
        </button>
        <div className="flex flex-col items-center gap-3 text-center">
          <Logo size={36} />
          <div className="flex flex-col gap-1">
            <h2 id="wi-signup-title" className="m-0 text-[20px] font-semibold leading-7 tracking-[-0.01em] text-ink">
              {asking ? `Send your question to ${asking.name}` : "Continue to Wi"}
            </h2>
            <p className="m-0 text-[13.5px] leading-5 text-text-secondary">
              Sign up or sign in with your WhatsApp number.<br />
              {asking ? "It's sent as soon as you're in." : "Your conversation so far is kept."}
            </p>
          </div>
        </div>
        {/* From Ask on an expert's page (owner, 2026-12-19): they see nothing was lost. */}
        {asking && (
          <blockquote className="m-0 line-clamp-4 rounded-2xl border border-border-subtle bg-surface-subtle px-4 py-3 text-[14px] leading-5 text-ink">
            {asking.text}
          </blockquote>
        )}
        <WhatsAppSignUp autoFocus />
        <SignUpTerms />
      </div>
    </div>
  );
}
