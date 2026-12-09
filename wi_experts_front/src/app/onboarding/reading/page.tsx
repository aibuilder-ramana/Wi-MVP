"use client";
// "Reading your profile": asks the server for the ideas to mention in the
// next step. One call per mount, shared across React StrictMode's double
// effect so it never pays twice.
import { useRouter } from "next/navigation";
import { useEffect, useRef, useState } from "react";
import {
  Button,
  Callout,
  Logo,
  ProgressSteps,
  Screen,
  ScreenHeader,
  ScreenTitle,
  type Step,
} from "@/components/ui";
import { ApiError } from "@/lib/api/client";
import { generateIdeas, setAboutYou } from "@/lib/api/expert";
import type { ExpertOut } from "@/lib/api/types";
import { setExpert } from "@/lib/expert/store";
import { useStepGuard } from "@/lib/expert/use-guard";
import { progressFor } from "@/lib/onboarding/steps";

type Phase = "working" | "error";

// Shared across mounts: StrictMode remounts the effect, not the module.
let ideasRequest: Promise<ExpertOut> | null = null;

export default function ReadingProfile() {
  const state = useStepGuard("reading");
  const progress = progressFor("reading", state.expert?.features);
  const router = useRouter();
  const [phase, setPhase] = useState<Phase>("working");
  const [error, setError] = useState("");
  const started = useRef(false);
  const [attempt, setAttempt] = useState(0);

  useEffect(() => {
    const expert = state.expert;
    if (!expert) return;
    if (started.current) return;
    started.current = true;
    if (expert.about_you?.ideas?.length) {
      router.replace("/onboarding/about-you");
      return;
    }
    const request = ideasRequest ?? generateIdeas();
    ideasRequest = request;
    request
      .then((updated) => {
        ideasRequest = null;
        setExpert(updated);
        router.replace("/onboarding/about-you");
      })
      .catch((err: unknown) => {
        ideasRequest = null;
        setError(messageOf(err));
        setPhase("error");
      });
  }, [router, state.expert, attempt]);

  async function skip() {
    const expert = state.expert;
    if (!expert) return;
    setPhase("working");
    try {
      const updated = await setAboutYou({ answer: "", input_mode: null, skipped: true });
      setExpert(updated);
      router.replace("/onboarding/about-you");
    } catch (err) {
      setError(messageOf(err));
      setPhase("error");
    }
  }

  const sourceLabel = state.expert?.source?.kind === "resume" ? "Reading your résumé" : "Reading your LinkedIn profile";
  const steps: Step[] = [
    { label: sourceLabel, status: "done" },
    {
      label: "Finding what to ask you about",
      status: phase === "error" ? "waiting" : "working",
    },
    { label: "Ready", status: "waiting" },
  ];

  return (
    <Screen
      header={<ScreenHeader label="Join Wi as an expert" progress={progress} />}
      footer={
        phase === "error" ? (
          <>
            <Button
              onClick={() => {
                setPhase("working");
                setError("");
                ideasRequest = null;
                started.current = false;
                setAttempt((n) => n + 1);
              }}
            >
              Try again
            </Button>
            <Button variant="link" onClick={() => void skip()}>
              Skip for now
            </Button>
          </>
        ) : undefined
      }
    >
      <div className="relative mt-6 size-16">
        {phase === "working" && (
          <span className="absolute inset-0 rounded-full bg-tint-blue animate-[wiPulse_1.6s_ease-out_infinite]" />
        )}
        <span className="relative flex size-16 items-center justify-center rounded-full bg-surface-card shadow-card">
          <Logo size={40} />
        </span>
      </div>
      <ScreenTitle title="Reading your profile" intro="This takes a few seconds." />
      <ProgressSteps steps={steps} />
      {phase === "error" && <Callout variant="consent">{error}</Callout>}
    </Screen>
  );
}

function messageOf(error: unknown): string {
  if (error instanceof ApiError) {
    if (error.code === "ai_budget") return "You've reached today's AI limit.";
    if (error.code === "source_missing") return "Add your LinkedIn or résumé first.";
    return error.message;
  }
  return "We couldn't read your profile. Try again or skip this step.";
}
