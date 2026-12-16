// Where the server says the expert can go. `next_action` is authoritative:
// a previous step can be visited (to edit), a later one redirects back.
import type { ExpertOut, NextAction } from "@/lib/api/types";
import { stepIndex, type StepSlug } from "@/lib/onboarding/steps";

/** The step the server allows right now, or null when the expert side is open. */
export function actionTarget(action: NextAction, expert: ExpertOut | null): StepSlug | null {
  switch (action) {
    case "connect_google":
      return "google";
    case "add_source":
      return "linkedin";
    case "about_you":
      // v2 has no About you: the server asks for the main expertise instead.
      if (expert?.features?.onboarding_v2) return "expertise";
      return expert?.about_you?.ideas?.length ? "about-you" : "reading";
    case "main_expertise":
      return "expertise";
    case "review_profile":
      return "profile";
    case "set_offerings":
      return "consultations";
    case "complete":
      // D42 has no twin round: v2 goes straight to ready. In the old flow it
      // is optional and "Later" still reaches ready (the end is always allowed).
      return expert?.features?.onboarding_v2 ? "ready" : expert?.features?.twin_training ? "twin" : "ready";
    default:
      // verify_identity / wait_identity / add_payout / wait_payout / none:
      // the onboarding is done; the expert area handles it.
      return null;
  }
}

export function pathFor(expert: ExpertOut | null): string {
  if (!expert) return "/onboarding/start";
  const target = actionTarget(expert.next_action, expert);
  return target ? `/onboarding/${target}` : "/me";
}

/** True when `slug` is at or before the step the server allows. */
export function canVisit(slug: StepSlug, expert: ExpertOut): boolean {
  if (expert.lifecycle !== "onboarding") return true;
  const target = actionTarget(expert.next_action, expert);
  if (!target) return true;
  // V2 never shows the twin, phone, OTP or the old Google step, whatever the flags say.
  if (expert.features?.onboarding_v2 && (slug === "twin" || slug === "phone" || slug === "otp" || slug === "google")) {
    return false;
  }
  if (slug === "twin" && !expert.features?.twin_training) return false;
  // "Later" on the optional twin round goes straight to the end.
  if (slug === "ready" && target === "twin") return true;
  const index = stepIndex(slug, expert.features);
  // A screen that isn't part of this flow (e.g. About you in v2) can't be visited.
  if (index === -1) return false;
  return index <= stepIndex(target, expert.features);
}

/** The screen after this one, when the server still allows it. */
export function nextOnboardingPath(expert: ExpertOut): string {
  return pathFor(expert);
}
