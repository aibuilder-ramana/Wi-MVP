"use client";
// Expert sign-up, step 1: verify the mobile number by sending Wi a WhatsApp
// message (owner, 2026-12-16; the "Wi Expert Onboarding" design canvas,
// drawn in this app's look). Welcome -> number -> WhatsApp opens with
// "Hi Wi! Ref 7K4M-2QXD" typed -> sent: verified (this browser is signed in) /
// not received yet / sent from another number. Someone already signed in with
// a number skips straight on. The steps after (Google, profile, expertise,
// terms) follow in ./steps.tsx.
// Server: wi_web_service/api/whatsapp_verify.py.
import { useCallback, useEffect, useRef, useState } from "react";
import { CheckIcon, ClockIcon, InfoIcon, LockIcon, Logo, SmartphoneIcon, SparkleIcon, Spinner, UserIcon, cn } from "@/components/ui";
import { isMember, useChatter } from "@/components/wi/ChatterContext";
import { PhoneInput, WhatsAppGlyph, primary, usePhone } from "@/components/wi/PhoneField";
import { Card, Check, ExpertSteps, Hint, Notice, Row, StepFrame, textButton } from "./steps";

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


  return (
    <div className="flex min-h-[calc(100dvh-52px)] justify-center px-4 py-8 sm:py-14 lg:px-12 lg:py-16">
      <div className="flex w-full max-w-[460px] flex-col lg:max-w-[880px]">
        {step === "expert" && <ExpertSteps google={google} />}

        {step === "welcome" && (
          <StepFrame step={null} icon={<Logo size={26} />} title="Welcome to the Wi Expert Network"
                     lead="Share what you know with people who need it. We're excited to have you onboard."
                     footer={<button type="button" onClick={getStarted} className={primary}>
                       {me?.is_expert ? "Go to your expert dashboard" : "Get started"}
                     </button>}>
            <Card title="3 simple steps">
              <Row icon={<SmartphoneIcon size={18} />} title="Verify your mobile number" detail="One WhatsApp message, then your email with Google" />
              <div className="h-px bg-border-subtle" />
              <Row icon={<UserIcon size={18} />} title="Review your public profile" detail="Your name, city and where people can find you" />
              <div className="h-px bg-border-subtle" />
              <Row icon={<SparkleIcon size={18} />} title="Confirm your expertise" detail="We suggest the areas; you keep the right ones" />
            </Card>
            <Hint icon={<ClockIcon size={15} />}>Takes about 3 minutes. You can stop and come back any time.</Hint>
          </StepFrame>
        )}

        {step === "phone" && (
          <StepFrame step="Verify" icon={<SmartphoneIcon size={20} />} title="Your mobile number"
                     lead="We'll verify it with one WhatsApp message."
                     footer={<button type="button" disabled={busy || !phone.enough} onClick={() => void verify()} className={primary}>
                       {busy ? <Spinner size={16} /> : <><WhatsAppGlyph size={17} />Verify on WhatsApp</>}
                     </button>}>
            <form className="flex flex-col gap-2" noValidate onSubmit={(e) => { e.preventDefault(); void verify(); }}>
              <label htmlFor="wi-expert-number" className="text-[13px] font-medium text-text-secondary">Mobile number</label>
              <PhoneInput phone={phone} id="wi-expert-number" autoFocus invalid={!!error} onEdit={() => setError("")} />
              {error && <p role="alert" className="m-0 text-[13px] text-danger-text">{error}</p>}
            </form>
            <Hint icon={<LockIcon size={15} />}>
              Your number stays private and is never shown on your profile. Your notifications come on WhatsApp; stop
              any time. <a href={PRIVACY} target="_blank" rel="noreferrer" className="font-medium text-ink underline underline-offset-2">Privacy Notice</a>
            </Hint>
          </StepFrame>
        )}

        {step === "send" && started && (notYet ? (
          <StepFrame step="Verify" icon={<ClockIcon size={20} />} title="We haven't got your message yet"
                     lead="Open WhatsApp again and send the message we typed for you. Opening the app alone doesn't verify your number."
                     footer={<>
                       <a href={started.whatsapp_url} target="_blank" rel="noreferrer" className={cn(primary, "no-underline hover:text-white")}>
                         <WhatsAppGlyph size={17} />Open WhatsApp again
                       </a>
                       <button type="button" onClick={differentNumber} className={textButton}>Use a different number</button>
                     </>}>
            <Hint icon={<InfoIcon size={15} />}>Is WhatsApp on a different number? Go back and use that one.</Hint>
          </StepFrame>
        ) : (
          <StepFrame step="Verify" icon={<WhatsAppGlyph size={20} />} title="Send the message on WhatsApp"
                     lead="WhatsApp opens with your message ready. Send it, then come back here."
                     footer={<a href={started.whatsapp_url} target="_blank" rel="noreferrer" className={cn(primary, "no-underline hover:text-white")}>
                       <WhatsAppGlyph size={17} />Open WhatsApp
                     </a>}>
            <Card title="Your message">
              <span className="self-end rounded-2xl rounded-br-md bg-[#dcf8c6] px-3.5 py-2.5 text-[15px] text-[#111b21]">{started.text}</span>
            </Card>
            <p className="m-0 flex items-center justify-center gap-2 text-[13px] text-text-muted" aria-live="polite">
              <Spinner size={14} />Waiting for your message…
            </p>
          </StepFrame>
        ))}

        {step === "mismatch" && mismatch && (
          <StepFrame step="Verify" icon={<SmartphoneIcon size={20} />} title="Use your WhatsApp number?"
                     lead="Your message came from a different number than the one you entered."
                     footer={<>
                       <button type="button" disabled={busy} onClick={() => void confirmSender()} className={primary}>
                         {busy ? <Spinner size={16} /> : `Use ${mismatch.sent_from.replace(/^•+\s•+\s/, "••• ")}`}
                       </button>
                       <button type="button" onClick={differentNumber} className={textButton}>Enter a different number</button>
                     </>}>
            <Card>
              <Row icon={<SmartphoneIcon size={18} />} title={mismatch.entered} detail="The number you entered" />
              <div className="h-px bg-border-subtle" />
              <Row icon={<WhatsAppGlyph size={18} />} title={mismatch.sent_from} detail="The number your message came from" />
            </Card>
            {error && <Notice tone="error">{error}</Notice>}
            <Hint icon={<InfoIcon size={15} />}>A WhatsApp message verifies the number it came from, so that&apos;s the one we can confirm.</Hint>
          </StepFrame>
        )}

        {step === "verified" && (
          <StepFrame step="Verify" icon={<span className="text-success"><CheckIcon size={22} /></span>} title="You're verified"
                     lead="Your number is confirmed, so you can carry on from here."
                     footer={<button type="button" onClick={() => setStep("expert")} className={primary}>Continue</button>}>
            <Card>
              <Row icon={<SmartphoneIcon size={18} />} title="Mobile number verified" detail={verifiedPhone} end={<Check />} />
              <div className="h-px bg-border-subtle" />
              <Row icon={<WhatsAppGlyph size={18} />} title="WhatsApp connected" detail="Notifications are on" end={<Check />} />
            </Card>
          </StepFrame>
        )}
      </div>
    </div>
  );
}

