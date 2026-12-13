"use client";
// End of onboarding. The server is the one that decides whether it can move
// onboarding -> registered; "missing" comes back with the exact steps.
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useCallback, useEffect, useRef, useState } from "react";
import {
  AwardIcon,
  Button,
  Callout,
  CheckIcon,
  IconTile,
  IdCardIcon,
  Screen,
  ScreenHeader,
  SelectableCard,
  Spinner,
  TrustNote,
} from "@/components/ui";
import { ApiError } from "@/lib/api/client";
import { completeOnboarding } from "@/lib/api/expert";
import { setExpert } from "@/lib/expert/store";
import { useStepGuard } from "@/lib/expert/use-guard";
import { formatDuration, formatMoney } from "@/lib/onboarding/pricing";

const MISSING_PATH: Record<string, string> = {
  identity: "/onboarding/google",
  source: "/onboarding/linkedin",
  profile: "/onboarding/profile",
  offerings: "/onboarding/consultations",
  terms: "/onboarding/start",
  privacy_notice: "/onboarding/start",
};

export default function Ready() {
  const state = useStepGuard("ready");
  const router = useRouter();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [missing, setMissing] = useState<string[]>([]);
  const finishing = useRef(false);

  const finish = useCallback(async (goToArea = true) => {
    setBusy(true);
    setError("");
    setMissing([]);
    try {
      const updated = await completeOnboarding();
      setExpert(updated);
      if (goToArea) router.replace(updated.lifecycle === "onboarding" ? "/onboarding/ready" : "/me");
    } catch (err) {
      if (err instanceof ApiError && err.code === "incomplete") {
        const list = Array.isArray(err.extra.missing) ? (err.extra.missing as string[]) : [];
        setMissing(list);
        setError("Some steps are still missing.");
      } else {
        setError(messageOf(err));
      }
    } finally {
      setBusy(false);
    }
  }, [router]);

  // V2 finishes by itself: the screen only shows the result and the way out.
  useEffect(() => {
    const expert = state.expert;
    if (!expert?.features?.onboarding_v2 || expert.lifecycle !== "onboarding" || finishing.current) return;
    finishing.current = true;
    void finish(false);
  }, [state.expert, finish]);

  if (state.status === "loading" || !state.expert) {
    return (
      <Screen header={<ScreenHeader label="Join Wi as an expert" progress={1} />}>
        <div className="flex flex-1 items-center justify-center">
          <Spinner size={24} className="text-brand-blue" />
        </div>
      </Screen>
    );
  }

  const expert = state.expert;
  const name = expert.identity ? [expert.identity.first_name, expert.identity.last_name].filter(Boolean).join(" ") : "Your profile";
  const verified = expert.identity_check.status === "verified";
  const done = expert.lifecycle !== "onboarding";
  const v2 = Boolean(expert.features?.onboarding_v2);

  if (v2) {
    return (
      <Screen
        header={<ScreenHeader label="Your profile is ready" progress={1} />}
        footer={
          done ? (
            <Button href="/me">Go to my Expert area</Button>
          ) : error ? (
            <Button onClick={() => void finish(false)}>Try again</Button>
          ) : (
            <Button busy={busy}>Finishing…</Button>
          )
        }
      >
        <div className="mt-4 flex flex-col items-start gap-4">
          <span className="inline-flex size-14 items-center justify-center rounded-full bg-success text-white animate-[wiShow_0.45s_ease-out]">
            <CheckIcon size={30} strokeWidth={2.5} />
          </span>
          <h1 className="display m-0 text-ink animate-[wiPop_0.45s_ease-out]">
            Your profile is ready{expert.identity ? `, ${expert.identity.first_name}` : ""}!
          </h1>
        </div>
        {error && <Callout variant="consent">{error}</Callout>}
      </Screen>
    );
  }

  return (
    <Screen
      header={<ScreenHeader label="Your profile is ready" progress={1} />}
      footer={
        done ? (
          <Button href="/me">Go to my Expert area</Button>
        ) : verified ? (
          <Button href="/me">Go to my Expert area</Button>
        ) : (
          <Button busy={busy} onClick={() => void finish()}>
            Finish
          </Button>
        )
      }
    >
      <div className="mt-4 flex flex-col items-start gap-4">
        <span className="inline-flex size-14 items-center justify-center rounded-full bg-success text-white animate-[wiShow_0.45s_ease-out]">
          <CheckIcon size={30} strokeWidth={2.5} />
        </span>
        <h1 className="display m-0 text-ink animate-[wiPop_0.45s_ease-out]">
          Your profile is ready{expert.identity ? `, ${expert.identity.first_name}` : ""}!
        </h1>
        <p className="body-lg m-0 text-text-secondary">
          {verified
            ? "You're verified: people can find you and book your consultations."
            : "One step before people can book you: get verified. It takes about 2 minutes."}
        </p>
      </div>

      {expert.profile && (
        <section className="flex flex-col gap-3 rounded-xl border border-border-subtle bg-surface-card p-4 shadow-lift">
          <div className="flex flex-col gap-0.5">
            <span className="label text-ink">{name}</span>
            <span className="caption text-text-secondary">{expert.profile.headline}</span>
          </div>
          <ul className="m-0 flex list-none flex-col gap-2 border-t border-border-subtle p-0 pt-3">
            {expert.offerings.map((offering) => (
              <li key={offering.id} className="body flex justify-between text-ink">
                <span>{formatDuration(offering.duration_minutes)} consultation</span>
                <span className="font-semibold">
                  {formatMoney(offering.price_minor / 100, offering.currency)}
                </span>
              </li>
            ))}
          </ul>
        </section>
      )}

      {!verified && (
        <section className="flex flex-col gap-3">
          <h2 className="h3 m-0 text-ink">What we&apos;ll check</h2>
          <SelectableCard
            leading={
              <IconTile>
                <IdCardIcon />
              </IconTile>
            }
            title="It's really you"
            detail="A photo of a government ID"
          />
          {expert.expertises
            .filter((item) => item.status !== "not_me" && item.credential !== "not_required")
            .map((item) => (
              <SelectableCard
                key={item.expertise}
                leading={
                  <IconTile>
                    <AwardIcon />
                  </IconTile>
                }
                title={`Your registration as ${item.title.toLowerCase()}`}
                detail="Wi's team checks it at the source"
              />
            ))}
        </section>
      )}

      {missing.length > 0 && (
        <Callout variant="consent">
          <p className="m-0">{error}</p>
          <ul className="m-0 mt-2 flex list-disc flex-col gap-1 pl-4">
            {missing.map((item) => (
              <li key={item}>
                <Link href={MISSING_PATH[item] ?? "/onboarding"} className="underline">
                  {item === "privacy_notice" ? "Privacy Notice" : item.replace("_", " ")}
                </Link>
              </li>
            ))}
          </ul>
        </Callout>
      )}

      <TrustNote>Wi only shows experts it has verified. That&apos;s why people trust who we recommend.</TrustNote>
    </Screen>
  );
}

function messageOf(error: unknown): string {
  if (error instanceof ApiError) return error.message;
  return "We couldn't finish your profile. Try again.";
}
