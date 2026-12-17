"use client";
// Small guards shared by the screens. They only redirect; the screen decides
// what to render while the state is loading or when there's an error.
import { useEffect } from "react";
import { useRouter } from "next/navigation";
import type { StepSlug } from "@/lib/onboarding/steps";
import { canVisit, pathFor } from "./routing";
import { useExpert, type ExpertState } from "./store";
import { useSigninConfig } from "./use-signin-config";

/** v3 (owner, 2026-12-17): sign-up is the user app's /expert-signup (WhatsApp, then Google).
 *  Someone without an expert side - signed out or a plain user - goes there. */
export function toUserAppSignUp() {
  // eslint-disable-next-line @next/next/no-location-assign-relative-destination -- the user app, outside /experts
  window.location.assign("/expert-signup");
}

const ENTRY_SLUGS = new Set<StepSlug>(["phone", "otp", "start"]);
// With v2, these screens do not exist at all (never the twin, nor About you).
const V2_HIDDEN_SLUGS = new Set<StepSlug>(["phone", "otp", "google", "twin", "reading", "about-you"]);

export function useStepGuard(slug: StepSlug): ExpertState {
  const router = useRouter();
  const state = useExpert();
  const config = useSigninConfig();

  useEffect(() => {
    if (!config || state.status === "loading" || state.status === "error") return;
    if (config.onboarding_v3 && (state.status === "signed_out" || state.status === "no_expert")) {
      toUserAppSignUp();
      return;
    }
    const v2 = config.onboarding_v2;
    if (state.status === "signed_out") {
      if (v2) {
        if (slug !== "start") router.replace("/onboarding/start");
        return;
      }
      if (slug !== "phone" && slug !== "otp") router.replace("/onboarding/phone");
      return;
    }
    if (state.status === "no_expert") {
      if (slug !== "start") router.replace("/onboarding/start");
      return;
    }
    const expert = state.expert!;
    if (v2 && V2_HIDDEN_SLUGS.has(slug)) {
      router.replace(pathFor(expert));
      return;
    }
    if (ENTRY_SLUGS.has(slug)) {
      router.replace(pathFor(expert));
      return;
    }
    if (!canVisit(slug, expert)) router.replace(pathFor(expert));
  }, [config, state.status, state.expert, slug, router]);

  return state;
}

/** The expert area and verification: onboarding must be complete first. */
export function useExpertAreaGuard(): ExpertState {
  const router = useRouter();
  const state = useExpert();
  const config = useSigninConfig();

  useEffect(() => {
    if (!config || state.status === "loading" || state.status === "error") return;
    if (config.onboarding_v3 && (state.status === "signed_out" || state.status === "no_expert")) {
      toUserAppSignUp();
      return;
    }
    if (state.status === "signed_out") {
      router.replace(config.onboarding_v2 ? "/onboarding/start" : "/onboarding/phone");
      return;
    }
    if (state.status === "no_expert") {
      router.replace("/onboarding/start");
      return;
    }
    if (state.expert!.lifecycle === "onboarding") {
      router.replace(pathFor(state.expert));
    }
  }, [config, state.status, state.expert, router]);

  return state;
}
