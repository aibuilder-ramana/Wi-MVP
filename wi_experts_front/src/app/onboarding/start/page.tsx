"use client";
// First screen after the number: accept the terms and privacy notice, which
// creates the expert side of the account on the server.
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState } from "react";
import { Button, Callout, Screen, ScreenHeader, ScreenTitle } from "@/components/ui";
import { ApiError } from "@/lib/api/client";
import { createExpert } from "@/lib/api/expert";
import { pathFor } from "@/lib/expert/routing";
import { getExpertState, refresh, setExpert } from "@/lib/expert/store";
import { useStepGuard } from "@/lib/expert/use-guard";
import { CONSENT_VERSIONS } from "@/lib/legal/versions";

export default function StartExpert() {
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
