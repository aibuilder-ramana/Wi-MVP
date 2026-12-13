"use client";
// First screen. Old flow: accept the terms and create the expert side with the
// phone number collected before. V2 (D42): accept the terms and continue with
// Google; there is no phone or OTP anywhere in v2.
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { Suspense, useEffect, useState } from "react";
import {
  Button,
  Callout,
  ConsentCheck,
  Screen,
  ScreenHeader,
  ScreenTitle,
  Spinner,
} from "@/components/ui";
import { ApiError } from "@/lib/api/client";
import type { ExpertSigninConfig } from "@/lib/api/expert-signin";
import { createExpert } from "@/lib/api/expert";
import { pathFor } from "@/lib/expert/routing";
import { getExpertState, refresh, setExpert } from "@/lib/expert/store";
import { useStepGuard } from "@/lib/expert/use-guard";
import { useSigninConfig } from "@/lib/expert/use-signin-config";
import { CONSENT_VERSIONS } from "@/lib/legal/versions";

const NOTICE: Record<string, string> = {
  failed: "We couldn't sign you in with Google. Please try again.",
  full: "Wi has reached its limit of new accounts. Please try again later.",
  terms: "Something changed on our side. Please try again later.",
};

export default function StartExpert() {
  return (
    <Suspense fallback={<StartLoading />}>
      <StartGate />
    </Suspense>
  );
}

function StartLoading() {
  return (
    <Screen header={<ScreenHeader label="Join Wi as an expert" />}>
      <div className="flex flex-1 items-center justify-center">
        <Spinner size={24} className="text-brand-blue" />
      </div>
    </Screen>
  );
}

function StartGate() {
  const config = useSigninConfig();
  if (!config) return <StartLoading />;
  return config.onboarding_v2 ? <GoogleStart config={config} /> : <OldStart />;
}

function GoogleStart({ config }: { config: ExpertSigninConfig }) {
  useStepGuard("start");
  const google = useSearchParams().get("google");
  const notice = google ? NOTICE[google] ?? "" : "";
  const [accepted, setAccepted] = useState(false);
  const [tz, setTz] = useState("");

  useEffect(() => {
    // eslint-disable-next-line react-hooks/set-state-in-effect -- the browser's time zone only exists after mount
    setTz(Intl.DateTimeFormat().resolvedOptions().timeZone);
  }, []);

  const { signin_available } = config;
  const params = new URLSearchParams();
  if (tz) params.set("tz", tz);
  params.set("terms", CONSENT_VERSIONS.terms);
  const href = `/auth/expert-google?${params.toString()}`;
  const ready = accepted && signin_available;

  return (
    <Screen
      header={<ScreenHeader label="Join Wi as an expert" />}
      footer={
        <Button
          href={ready ? href : undefined}
          external
          disabled={!ready}
          hint={
            signin_available
              ? accepted
                ? undefined
                : "Accept the terms to continue"
              : "Sign-in with Google isn't available right now."
          }
        >
          Continue with Google
        </Button>
      }
    >
      <ScreenTitle
        title="Join Wi as an expert"
        intro="Share what you know, set your own price, and help people one conversation at a time."
      />
      <ConsentCheck checked={accepted} onChange={setAccepted}>
        I agree to the{" "}
        <Link href="/legal/terms" className="text-brand-blue underline">
          Terms
        </Link>{" "}
        and the{" "}
        <Link href="/legal/privacy" className="text-brand-blue underline">
          Privacy Notice
        </Link>
        .
      </ConsentCheck>
      {notice && <Callout variant="consent">{notice}</Callout>}
    </Screen>
  );
}

function OldStart() {
  useStepGuard("start");
  const router = useRouter();
  const [accepted, setAccepted] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  async function start() {
    setBusy(true);
    setError("");
    try {
      const expert = await createExpert([
        { kind: "terms", version: CONSENT_VERSIONS.terms },
        { kind: "privacy_notice", version: CONSENT_VERSIONS.privacy_notice },
      ]);
      setExpert(expert);
      router.replace(pathFor(expert));
    } catch (err) {
      if (err instanceof ApiError && err.code === "expert_exists") {
        await refresh();
        const next = getExpertState().expert;
        router.replace(next ? pathFor(next) : "/onboarding/start");
        return;
      }
      setError(messageOf(err));
    } finally {
      setBusy(false);
    }
  }

  return (
    <Screen
      header={<ScreenHeader label="Join Wi as an expert" />}
      footer={
        <Button disabled={!accepted || busy} busy={busy} hint={!accepted ? "Accept the terms to continue" : undefined} onClick={() => void start()}>
          Start
        </Button>
      }
    >
      <ScreenTitle
        title="Join Wi as an expert"
        intro="Share what you know, set your own price, and help people one conversation at a time."
      />
      <label className="flex cursor-pointer items-start gap-3 rounded-xl border border-border-subtle bg-surface-card p-4">
        <input
          type="checkbox"
          checked={accepted}
          onChange={(e) => setAccepted(e.target.checked)}
          className="mt-0.5 size-5 shrink-0 accent-brand-blue"
        />
        <span className="body m-0 text-text-secondary">
          I agree to the{" "}
          <Link href="/legal/terms" className="text-brand-blue underline">
            Terms
          </Link>{" "}
          and the{" "}
          <Link href="/legal/privacy" className="text-brand-blue underline">
            Privacy Notice
          </Link>
          .
        </span>
      </label>
      {error && <Callout variant="consent">{error}</Callout>}
    </Screen>
  );
}

function messageOf(error: unknown): string {
  if (error instanceof ApiError) {
    if (error.code === "market_not_open") return "Wi Experts is open in India and the US for now.";
    if (error.code === "consent_required") return "Please accept the current terms to continue.";
    return error.message;
  }
  return "We couldn't start your expert profile. Try again.";
}
