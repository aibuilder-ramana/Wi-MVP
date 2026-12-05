"use client";
// The code the backend sent on WhatsApp. In local development the code in
// the database is replaced with 123456 (see the run log), never printed by
// the API.
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";
import { Button, Callout, CheckIcon, OtpInput, Screen, ScreenHeader, ScreenTitle } from "@/components/ui";
import { ApiError } from "@/lib/api/client";
import { requestOtp, verifyOtp } from "@/lib/api/expert";
import { pathFor } from "@/lib/expert/routing";
import { getExpertState, refresh } from "@/lib/expert/store";
import { useStepGuard } from "@/lib/expert/use-guard";
import { PHONE_STORAGE_KEY, prettyPhone } from "@/lib/onboarding/phone";

const RESEND_SECONDS = 30;

export default function Otp() {
  useStepGuard("otp");
  const router = useRouter();
  const [phone, setPhone] = useState("");
  const [code, setCode] = useState("");
  const [left, setLeft] = useState(RESEND_SECONDS);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  useEffect(() => {
    const saved = window.sessionStorage.getItem(PHONE_STORAGE_KEY);
    if (!saved) {
      router.replace("/onboarding/phone");
      return;
    }
    // eslint-disable-next-line react-hooks/set-state-in-effect -- sessionStorage is browser-only; read once on mount
    setPhone(saved);
  }, [router]);

  useEffect(() => {
    if (left <= 0) return;
    const timer = setTimeout(() => setLeft((n) => n - 1), 1000);
    return () => clearTimeout(timer);
  }, [left]);

  const complete = code.length === 6;

  async function verify() {
    if (!phone) return;
    setBusy(true);
    setError("");
    try {
      await verifyOtp(phone, code);
      await refresh();
      const state = getExpertState();
      router.replace(state.expert ? pathFor(state.expert) : "/onboarding/start");
    } catch (err) {
      setError(messageOf(err));
    } finally {
      setBusy(false);
    }
  }

  async function resend() {
    if (!phone) return;
    setError("");
    try {
      await requestOtp(phone);
      setLeft(RESEND_SECONDS);
    } catch (err) {
      setError(messageOf(err));
    }
  }

  return (
    <Screen
      header={<ScreenHeader label="Join Wi as an expert" />}
      footer={
        <Button disabled={!complete || busy || !phone} busy={busy} hint="Enter the 6-digit code" onClick={() => void verify()}>
          Verify and continue
        </Button>
      }
    >
      <ScreenTitle
        title="Enter the code"
        intro={
          <>
            Sent on WhatsApp to <strong className="text-ink">{phone ? prettyPhone(phone) : "your number"}</strong> ·{" "}
            <Link href="/onboarding/phone">Change</Link>
          </>
        }
      />
      <OtpInput value={code} onChange={setCode} autoFocus />
      <div className="flex flex-col gap-1">
        <p aria-live="polite" className="link-text m-0 flex min-h-touch items-center gap-1.5">
          {complete ? (
            <span className="flex items-center gap-1.5 text-success-ink">
              <CheckIcon size={18} /> Code complete
            </span>
          ) : (
            <>
              <span className="font-normal text-text-muted">Didn&apos;t get it?</span>
              {left > 0 ? (
                <span className="text-text-secondary tabular-nums">Resend in 0:{String(left).padStart(2, "0")}</span>
              ) : (
                <button
                  type="button"
                  onClick={() => void resend()}
                  className="min-h-touch text-brand-blue hover:text-ink"
                >
                  Resend code
                </button>
              )}
            </>
          )}
        </p>
      </div>
      {error && <Callout variant="consent">{error}</Callout>}
    </Screen>
  );
}

function messageOf(error: unknown): string {
  if (error instanceof ApiError) {
    if (error.status === 401) return "Incorrect or expired code.";
    return error.message;
  }
  return "We couldn't verify the code. Try again.";
}
