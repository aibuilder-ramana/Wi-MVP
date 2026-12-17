"use client";
// Login by code: mobile number, then the code sent on WhatsApp, then
// back to where the person was going (`?next=`, validated by `safeNext`: internal paths only).
// No footer navigation here. The screen reuses the onboarding's number and code fields.
import { useRouter, useSearchParams } from "next/navigation";
import { Suspense, useEffect, useState } from "react";
import {
  Button,
  Callout,
  CheckIcon,
  OtpInput,
  PhoneField,
  Screen,
  ScreenHeader,
  ScreenTitle,
  Spinner,
  TextAction,
} from "@/components/ui";
import { ApiError } from "@/lib/api/client";
import { requestOtp, verifyOtp } from "@/lib/api/expert";
import { safeNext } from "@/lib/chats/next";
import { refreshSession } from "@/lib/chats/session";
import { refresh as refreshExpert } from "@/lib/expert/store";
import { useSigninConfig } from "@/lib/expert/use-signin-config";
import { toUserAppSignUp } from "@/lib/expert/use-guard";
import { countryById, PHONE_DIGITS, prettyPhone, type CountryId } from "@/lib/onboarding/phone";

const RESEND_SECONDS = 30;

export default function Login() {
  return (
    <Suspense
      fallback={
        <Screen header={<ScreenHeader label="Log in to Wi" />}>
          <div className="flex flex-1 items-center justify-center">
            <Spinner size={24} className="text-brand-blue" />
          </div>
        </Screen>
      }
    >
      <LoginSteps />
    </Suspense>
  );
}

function LoginSteps() {
  const router = useRouter();
  const config = useSigninConfig();
  const next = safeNext(useSearchParams().get("next"));
  const [countryId, setCountryId] = useState<CountryId>("in");
  const [digits, setDigits] = useState("");
  const [phone, setPhone] = useState<string | null>(null); // E.164 once the code was sent
  const [code, setCode] = useState("");
  const [left, setLeft] = useState(RESEND_SECONDS);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  useEffect(() => {
    // v3: the WhatsApp sign-in and sign-up live in the user app (/expert-signup).
    if (config?.onboarding_v3) toUserAppSignUp();
    else if (config?.onboarding_v2) router.replace("/onboarding/start");
  }, [config, router]);

  const country = countryById(countryId);
  const numberOk = country.valid(digits);
  const errorText = digits.length === PHONE_DIGITS && !numberOk ? country.invalid : undefined;
  const complete = code.length === 6;

  useEffect(() => {
    if (phone === null || left <= 0) return;
    const timer = setTimeout(() => setLeft((n) => n - 1), 1000);
    return () => clearTimeout(timer);
  }, [phone, left]);

  if (config === null || config.onboarding_v2) {
    return (
      <Screen header={<ScreenHeader label="Join Wi as an expert" />}>
        <div className="flex flex-1 items-center justify-center">
          <Spinner size={24} className="text-brand-blue" />
        </div>
      </Screen>
    );
  }

  async function sendCode() {
    const number = `${country.dial}${digits}`;
    setBusy(true);
    setError("");
    try {
      await requestOtp(number);
      setPhone(number);
      setCode("");
      setLeft(RESEND_SECONDS);
    } catch (err) {
      setError(messageOf(err, "We couldn't send the code. Try again."));
    } finally {
      setBusy(false);
    }
  }

  async function verify() {
    if (!phone) return;
    setBusy(true);
    setError("");
    try {
      await verifyOtp(phone, code);
      // The session cookie is set: re-read who this is before leaving the login.
      await Promise.all([refreshSession(), refreshExpert()]);
      router.replace(next);
    } catch (err) {
      setError(messageOf(err, "We couldn't verify the code. Try again."));
      setBusy(false);
    }
  }

  if (phone === null) {
    return (
      <Screen
        header={<ScreenHeader label="Log in to Wi" />}
        footer={
          <Button
            disabled={!numberOk || busy}
            busy={busy}
            hint={errorText ? undefined : "Enter your mobile number"}
            onClick={() => void sendCode()}
          >
            Send me a code
          </Button>
        }
      >
        <ScreenTitle title="What's your mobile number?" intro="We'll send you a code on WhatsApp to log you in." />
        <PhoneField
          country={country}
          onCountryChange={(id) => {
            setCountryId(id);
            setDigits("");
          }}
          digits={digits}
          onDigitsChange={setDigits}
          error={errorText}
          autoFocus
        />
        {error && <Callout variant="consent">{error}</Callout>}
      </Screen>
    );
  }

  return (
    <Screen
      header={<ScreenHeader label="Log in to Wi" />}
      footer={
        <Button disabled={!complete || busy} busy={busy} hint="Enter the 6-digit code" onClick={() => void verify()}>
          Log in
        </Button>
      }
    >
      <ScreenTitle
        title="Enter the code"
        intro={
          <>
            Sent on WhatsApp to <strong className="text-ink">{prettyPhone(phone)}</strong>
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
                  onClick={() => void sendCode()}
                  className="min-h-touch text-brand-blue hover:text-ink"
                >
                  Resend code
                </button>
              )}
            </>
          )}
        </p>
        <TextAction
          onClick={() => {
            setPhone(null);
            setError("");
          }}
        >
          Change number
        </TextAction>
      </div>
      {error && <Callout variant="consent">{error}</Callout>}
    </Screen>
  );
}

function messageOf(error: unknown, fallback: string): string {
  if (error instanceof ApiError) {
    if (error.status === 401) return "Incorrect or expired code.";
    if (error.status === 403) return "Wi isn't taking new sign-ups right now.";
    if (error.status === 400) return "Please enter a valid phone number.";
    return error.message;
  }
  return fallback;
}
