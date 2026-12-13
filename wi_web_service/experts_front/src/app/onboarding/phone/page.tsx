"use client";
// Login is the mobile number. The backend sends a real WhatsApp code; the
// local workflow replaces it with a known code before it's typed.
import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";
import { Button, Callout, PhoneField, Screen, ScreenHeader, ScreenTitle, Spinner } from "@/components/ui";
import { ApiError } from "@/lib/api/client";
import { requestOtp } from "@/lib/api/expert";
import { useStepGuard } from "@/lib/expert/use-guard";
import { countryById, parsePhone, PHONE_DIGITS, PHONE_STORAGE_KEY, type CountryId } from "@/lib/onboarding/phone";

export default function Phone() {
  const state = useStepGuard("phone");
  const router = useRouter();
  const [typed, setTyped] = useState<string | null>(null);
  const [picked, setPicked] = useState<CountryId | null>(null);
  const [savedPhone, setSavedPhone] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  useEffect(() => {
    const saved = window.sessionStorage.getItem(PHONE_STORAGE_KEY) ?? "";
    // eslint-disable-next-line react-hooks/set-state-in-effect -- sessionStorage is browser-only; read once on mount
    setSavedPhone(saved);
    if (saved) {
      const parsed = parsePhone(saved);
      setPicked(parsed.country.id);
      setTyped(parsed.digits);
    }
  }, []);

  const saved = parsePhone(savedPhone);
  const country = picked ? countryById(picked) : saved.country;
  const digits = typed ?? saved.digits;
  const ok = country.valid(digits);
  const errorText = digits.length === PHONE_DIGITS && !ok ? country.invalid : undefined;

  async function send() {
    const phone = `${country.dial}${digits}`;
    setBusy(true);
    setError("");
    try {
      window.sessionStorage.setItem(PHONE_STORAGE_KEY, phone);
      await requestOtp(phone);
      router.push("/onboarding/otp");
    } catch (err) {
      setError(messageOf(err));
    } finally {
      setBusy(false);
    }
  }

  if (state.status === "loading") {
    return (
      <Screen header={<ScreenHeader label="Join Wi as an expert" />}>
        <div className="flex flex-1 items-center justify-center">
          <Spinner size={24} className="text-brand-blue" />
        </div>
      </Screen>
    );
  }

  return (
    <Screen
      header={<ScreenHeader label="Join Wi as an expert" progress={0} />}
      footer={
        <Button
          disabled={!ok || busy}
          busy={busy}
          hint={errorText ? undefined : "Enter your mobile number"}
          onClick={() => void send()}
        >
          Send me a code
        </Button>
      }
    >
      <ScreenTitle
        title="What's your mobile number?"
        intro="We'll send you a code on WhatsApp. It's also how you log in."
      />
      <PhoneField
        country={country}
        onCountryChange={(id) => {
          setPicked(id);
          setTyped(digits);
        }}
        digits={digits}
        onDigitsChange={setTyped}
        error={errorText}
        autoFocus
      />
      {error && <Callout variant="consent">{error}</Callout>}
    </Screen>
  );
}

function messageOf(error: unknown): string {
  if (error instanceof ApiError) {
    if (error.status === 403) return "Wi isn't taking new sign-ups right now.";
    if (error.status === 502) return "We couldn't send the code. Try again.";
    if (error.status === 400) return "Please enter a valid phone number.";
    return error.message;
  }
  return "We couldn't send the code. Try again.";
}
