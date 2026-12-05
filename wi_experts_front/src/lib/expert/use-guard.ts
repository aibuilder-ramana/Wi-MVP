"use client";
// Small guards shared by the screens. They only redirect; the screen decides
// what to render while the state is loading or when there's an error.
import { useEffect } from "react";
import { useRouter } from "next/navigation";
import type { StepSlug } from "@/lib/onboarding/steps";
import { canVisit, pathFor } from "./routing";
import { useExpert, type ExpertState } from "./store";

export function useStepGuard(slug: StepSlug): ExpertState {
  const router = useRouter();
  const state = useExpert();

  useEffect(() => {
    if (state.status === "loading" || state.status === "error") return;
    if (state.status === "signed_out") {
      if (slug !== "phone" && slug !== "otp") router.replace("/onboarding/phone");
      return;
    }
    if (state.status === "no_expert") {
      if (slug !== "start") router.replace("/onboarding/start");
      return;
    }
    const expert = state.expert!;
    if (slug === "phone" || slug === "otp" || slug === "start") {
      router.replace(pathFor(expert));
      return;
    }
    if (!canVisit(slug, expert)) router.replace(pathFor(expert));
  }, [state.status, state.expert, slug, router]);

  return state;
}

/** The expert area and verification: onboarding must be complete first. */
export function useExpertAreaGuard(): ExpertState {
  const router = useRouter();
  const state = useExpert();

  useEffect(() => {
    if (state.status === "loading" || state.status === "error") return;
    if (state.status === "signed_out") {
      router.replace("/onboarding/phone");
      return;
    }
    if (state.status === "no_expert") {
      router.replace("/onboarding/start");
      return;
    }
    if (state.expert!.lifecycle === "onboarding") {
      router.replace(pathFor(state.expert));
    }
  }, [state.status, state.expert, router]);

  return state;
}
