"use client";
// Expert sign-up, step 1: verify the mobile number by sending Wi a WhatsApp
// message (owner, 2026-12-16; the "Wi Expert Onboarding" design canvas,
// drawn in this app's look). Welcome -> number -> WhatsApp opens with
// "Hi Wi! Ref 7K4M-2QXD" typed -> sent: verified (this browser is signed in) /
// not received yet / sent from another number. Someone already signed in with
// a number skips straight on. The steps after (Google, profile, expertise,
// terms) follow in ./steps.tsx.
// Server: wi_web_service/api/whatsapp_verify.py.
import { useCallback, useEffect, useRef, useState, type ReactNode } from "react";
import { CheckIcon, Spinner, cn } from "@/components/ui";
import { isMember, useChatter } from "@/components/wi/ChatterContext";
import { PhoneInput, WhatsAppGlyph, primary, usePhone } from "@/components/wi/PhoneField";
import { ExpertSteps } from "./steps";

const DASHBOARD = "/experts/me";
const POLL_MS = 2500;
const NOT_YET_MS = 12_000;      // back from WhatsApp this long and still nothing: "we haven't got it yet"
const PRIVACY = "https://getwi.app/privacy-policy.html";

type Step = "welcome" | "phone" | "send" | "mismatch" | "verified" | "expert";
type Started = { ref: string; text: string; whatsapp_url: string };
type Status =
  | { status: "none" }
  | { status: "pending"; ref: string }
  | { status: "mismatch"; entered: string; sent_from: string }
  | { status: "verified"; phone: string };

async function call<T>(path: string, init?: RequestInit): Promise<{ ok: true; data: T } | { ok: false; message: string }> {
  // Not apiFetch: a 401/410 here is an answer for this page, not a reason to leave it.
  try {
    const response = await fetch(path, { credentials: "same-origin", ...init });
    const data = (await response.json().catch(() => null)) as (T & { detail?: unknown }) | null;
    if (response.ok && data) return { ok: true, data };
    const detail = typeof data?.detail === "string" ? data.detail : "";
    return { ok: false, message: detail || (response.status === 429 ? "Too many tries. Please wait a while." : "Something went wrong. Please try again.") };
  } catch {
    return { ok: false, message: "No connection. Please try again." };
  }
}

const post = <T,>(path: string, body?: unknown) =>
  call<T>(path, { method: "POST", headers: { "Content-Type": "application/json" }, body: body === undefined ? undefined : JSON.stringify(body) });

const go = (path: string) => {
  window.location.assign(path);
};

export default function ExpertSignUp() {
  const { me } = useChatter();
  const phone = usePhone();
  const [step, setStep] = useState<Step>("welcome");
  const [started, setStarted] = useState<Started | null>(null);
  const [notYet, setNotYet] = useState(false);
  const [mismatch, setMismatch] = useState<{ entered: string; sent_from: string } | null>(null);
  const [verifiedPhone, setVerifiedPhone] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const leftAt = useRef(0);

  // Back from Google (?google=ok|denied|failed): the expert steps.
  const [google] = useState<string | null>(() =>
    typeof window === "undefined" ? null : new URLSearchParams(window.location.search).get("google"));
  useEffect(() => {
    if (!google) return;
    window.history.replaceState(null, "", window.location.pathname);
    const later = window.setTimeout(() => setStep("expert"), 0);
    return () => window.clearTimeout(later);
  }, [google]);

  // The resume link Wi sent on WhatsApp (#resume=...), opened on the phone.
  useEffect(() => {
    const token = new URLSearchParams(window.location.hash.slice(1)).get("resume");
    if (!token) return;
    window.history.replaceState(null, "", window.location.pathname);
    void post<{ phone: string }>("/api/whatsapp-verify/resume", { token }).then((r) => {
      if (r.ok) {
        setVerifiedPhone(r.data.phone);
        setStep("verified");
      } else {
        setError(r.message);
        setStep("phone");
      }
    });
  }, []);

  // Waiting for the message: the server is asked every few seconds, only while this screen waits.
  const poll = useCallback(async () => {
    const r = await call<Status>("/api/whatsapp-verify/status");
    if (!r.ok) return;
    if (r.data.status === "verified") {
      setVerifiedPhone(r.data.phone);
      setStep("verified");
    } else if (r.data.status === "mismatch") {
      setMismatch({ entered: r.data.entered, sent_from: r.data.sent_from });
      setStep("mismatch");
    } else if (r.data.status === "none") {
      setError("That took too long. Please start again.");
      setStep("phone");
    }
  }, []);
  useEffect(() => {
    if (step !== "send") return;
    const timer = window.setInterval(() => document.visibilityState === "visible" && void poll(), POLL_MS);
    const back = () => {
      if (document.visibilityState === "hidden") leftAt.current = Date.now();
      else if (leftAt.current) {
        void poll();
        window.setTimeout(() => setNotYet(true), NOT_YET_MS);
      }
    };
    document.addEventListener("visibilitychange", back);
    return () => {
      window.clearInterval(timer);
      document.removeEventListener("visibilitychange", back);
    };
  }, [step, poll]);

  const getStarted = () => {
    if (me?.is_expert) return go(DASHBOARD);
    if (isMember(me) && me?.has_whatsapp) return setStep("expert");   // a user already: no WhatsApp step
    setStep("phone");
  };

  const verify = async () => {
    if (busy) return;
    if (!phone.enough) return setError("Enter your mobile number.");
    setBusy(true);
    setError("");
    const r = await post<Started>("/api/whatsapp-verify/start", { phone_number: phone.phone });
    setBusy(false);
    if (!r.ok) return setError(r.message);
    setStarted(r.data);
    setNotYet(false);
    leftAt.current = 0;
    setStep("send");
    window.open(r.data.whatsapp_url, "_blank", "noopener");
  };

  const confirmSender = async () => {
    setBusy(true);
    const r = await post<{ phone: string }>("/api/whatsapp-verify/use-sender");
    setBusy(false);
    if (!r.ok) return setError(r.message);
    setVerifiedPhone(r.data.phone);
    setStep("verified");
  };

  const differentNumber = () => {
    setError("");
    setMismatch(null);
    setStep("phone");
  };

  const progress = step === "welcome" || step === "expert" ? null : step === "verified" ? 1 : 0.5;

  return (
    <div className="flex min-h-[calc(100dvh-52px)] justify-center px-4 py-8 sm:py-14">
      <div className="flex w-full max-w-[440px] flex-col gap-6">
        {progress !== null && <Progress done={progress} />}
        {step === "expert" && <ExpertSteps google={google} />}

        {step === "welcome" && (
          <>
            <div className="flex flex-col gap-2">
              <h1 className="hero m-0 text-ink">Welcome to the Wi Expert Network</h1>
              <p className="m-0 text-base leading-6 text-text-secondary">We&apos;re excited to have you onboard.</p>
            </div>
            <Card>
              <h2 className="m-0 text-[15px] font-semibold text-ink">3 simple steps</h2>
              <ol className="m-0 flex list-none flex-col gap-3.5 p-0">
                {["Verify your mobile number & email", "Review your public profile", "Confirm your expertise"].map((t, i) => (
                  <li key={t} className="flex items-center gap-3 text-[15px] text-ink">
                    <span aria-hidden="true" className="flex size-8 shrink-0 items-center justify-center rounded-pill bg-surface-subtle text-[13px] font-semibold text-text-secondary">{i + 1}</span>
                    {t}
                  </li>
                ))}
              </ol>
            </Card>
            <button type="button" onClick={getStarted} className={primary}>
              {me?.is_expert ? "Go to your expert dashboard" : "Get started"}
            </button>
          </>
        )}

        {step === "phone" && (
          <>
            <Heading title="Your mobile number" lead="We will send you a WhatsApp message to verify." />
            <form className="flex flex-col gap-3" noValidate onSubmit={(e) => { e.preventDefault(); void verify(); }}>
              <label htmlFor="wi-expert-number" className="text-[13px] font-medium text-ink">Mobile number</label>
              <PhoneInput phone={phone} id="wi-expert-number" autoFocus invalid={!!error} onEdit={() => setError("")} />
              {error && <p role="alert" className="m-0 text-[13px] text-danger-text">{error}</p>}
              <button type="submit" disabled={busy || !phone.enough} className={primary}>
                {busy ? <Spinner size={16} /> : "Verify"}
              </button>
            </form>
            <Note>
              Your number stays private. It&apos;s never shown on your profile. We&apos;ll also send your notifications on
              WhatsApp, and you can stop any time. Read the <a href={PRIVACY} target="_blank" rel="noreferrer" className="font-medium text-ink underline underline-offset-2">Privacy Notice</a>.
            </Note>
          </>
        )}

        {step === "send" && started && (
          notYet ? (
            <>
              <Heading title="We haven't got your message yet"
                       lead="Open WhatsApp again and send the message we typed for you. Opening the app alone doesn't verify your number." />
              <a href={started.whatsapp_url} target="_blank" rel="noreferrer" className={cn(primary, "no-underline hover:text-surface-card")}>
                <WhatsAppGlyph size={17} />Open WhatsApp again
              </a>
              <button type="button" onClick={differentNumber} className="self-center text-sm font-medium text-ink underline underline-offset-2">
                Use a different number
              </button>
              <Note>Is WhatsApp on a different number? Go back and use that one.</Note>
            </>
          ) : (
            <>
              <Heading title="Send the message on WhatsApp" lead="WhatsApp opens with your message ready. Just send it, then come back here." />
              <Card>
                <span className="caption text-text-muted">Your message</span>
                <span className="self-start rounded-2xl rounded-br-md bg-surface-subtle px-3.5 py-2.5 text-[15px] text-ink">{started.text}</span>
              </Card>
              <a href={started.whatsapp_url} target="_blank" rel="noreferrer" className={cn(primary, "no-underline hover:text-surface-card")}>
                <WhatsAppGlyph size={17} />Open WhatsApp
              </a>
              <p className="m-0 flex items-center justify-center gap-2 text-[13px] text-text-muted" aria-live="polite">
                <Spinner size={14} />Waiting for your message…
              </p>
            </>
          )
        )}

        {step === "mismatch" && mismatch && (
          <>
            <Heading title="Use your WhatsApp number?" lead="Your message came from a different number than the one you entered." />
            <Card>
              <dl className="m-0 flex flex-col gap-3 text-[15px]">
                <div className="flex justify-between gap-3"><dt className="text-text-secondary">You entered</dt><dd className="m-0 font-medium text-ink">{mismatch.entered}</dd></div>
                <div className="flex justify-between gap-3"><dt className="text-text-secondary">Message came from</dt><dd className="m-0 font-medium text-ink">{mismatch.sent_from}</dd></div>
              </dl>
            </Card>
            {error && <p role="alert" className="m-0 text-[13px] text-danger-text">{error}</p>}
            <button type="button" disabled={busy} onClick={() => void confirmSender()} className={primary}>
              {busy ? <Spinner size={16} /> : `Use ${mismatch.sent_from.replace(/^•+\s•+\s/, "••• ")}`}
            </button>
            <button type="button" onClick={differentNumber} className="self-center text-sm font-medium text-ink underline underline-offset-2">
              Enter a different number
            </button>
            <Note>Sending a WhatsApp message verifies the number it came from, so that&apos;s the one we can confirm.</Note>
          </>
        )}

        {step === "verified" && (
          <>
            <span className="flex size-14 items-center justify-center rounded-pill bg-success text-white"><CheckIcon size={26} /></span>
            <Heading title="You're verified" lead="Your number is confirmed, so you can carry on from here." />
            <Card>
              <Done title="Mobile number verified" detail={verifiedPhone} />
              <div className="h-px bg-border-subtle" />
              <Done title="WhatsApp connected" detail="Notifications are on" />
            </Card>
            <button type="button" onClick={() => setStep("expert")} className={primary}>Continue</button>
          </>
        )}
      </div>
    </div>
  );
}

/** Step 1 of 4 (Verify), as the canvas's header bar. */
function Progress({ done }: { done: number }) {
  return (
    <div className="flex flex-col gap-2">
      <span className="caption text-text-muted">Step 1 of 4 · Verify</span>
      <div className="flex gap-1.5" role="img" aria-label="Step 1 of 4: Verify">
        {[0, 1, 2, 3].map((i) => (
          <span key={i} className="h-1 flex-1 overflow-hidden rounded-pill bg-surface-sunk">
            <span className="block h-1 rounded-pill bg-ink transition-[width] duration-500" style={{ width: i === 0 ? `${done * 100}%` : "0%" }} />
          </span>
        ))}
      </div>
    </div>
  );
}

function Heading({ title, lead }: { title: string; lead: string }) {
  return (
    <div className="flex flex-col gap-2">
      <h1 className="m-0 text-[26px] font-semibold leading-8 tracking-[-0.01em] text-ink">{title}</h1>
      <p className="m-0 text-[15px] leading-6 text-text-secondary">{lead}</p>
    </div>
  );
}

function Card({ children }: { children: ReactNode }) {
  return <div className="flex flex-col gap-3 rounded-2xl border border-border-subtle bg-surface-card p-5">{children}</div>;
}

function Note({ children }: { children: ReactNode }) {
  return <p className="m-0 rounded-xl bg-surface-subtle px-4 py-3 text-[13px] leading-5 text-text-secondary">{children}</p>;
}

function Done({ title, detail }: { title: string; detail: string }) {
  return (
    <div className="flex items-center gap-3">
      <span className="flex size-6 shrink-0 items-center justify-center rounded-pill bg-success text-white"><CheckIcon size={14} /></span>
      <span className="flex flex-col">
        <span className="text-[15px] font-medium text-ink">{title}</span>
        {detail && <span className="text-[13px] text-text-secondary">{detail}</span>}
      </span>
    </div>
  );
}
