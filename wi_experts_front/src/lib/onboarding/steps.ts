// Order of the onboarding. The server's next_action decides how far the
// expert can go; this list only places the screens and the progress bar.
// Each step has its own app/onboarding/<slug>/page.tsx. The twin round is
// optional and only exists with EXPERT_TWIN_TRAINING_ENABLED (X10).
import type { FeaturesOut } from "@/lib/api/types";

const baseSteps = [
  { slug: "phone", title: "Your mobile number" },
  { slug: "otp", title: "Enter the code" },
  { slug: "start", title: "Join Wi as an expert" },
  { slug: "google", title: "Continue with Google" },
  { slug: "linkedin", title: "Your LinkedIn or résumé" },
  { slug: "reading", title: "Reading your profile" },
  { slug: "about-you", title: "Tell us about you" },
  { slug: "profile", title: "Your profile" },
  { slug: "consultations", title: "Your consultation fee" },
  { slug: "ready", title: "Your profile is ready" },
] as const;

const twinStep = { slug: "twin", title: "Meet your twin" } as const;

export type StepSlug = (typeof baseSteps)[number]["slug"] | typeof twinStep.slug;

export interface OnboardingStep {
  slug: StepSlug;
  title: string;
}

export interface StepInfo extends OnboardingStep {
  index: number;
  /** For ScreenHeader: 0 on the first step, 1 on the last. */
  progress: number;
  nextPath: string;
}

/** The steps in order, with the optional twin round before "ready". */
export function stepsFor(features?: FeaturesOut | null): OnboardingStep[] {
  const steps: OnboardingStep[] = baseSteps.map((step) => ({ ...step }));
  if (features?.twin_training) {
    const ready = steps.findIndex((step) => step.slug === "ready");
    steps.splice(ready, 0, twinStep);
  }
  return steps;
}

export function stepIndex(slug: StepSlug, features?: FeaturesOut | null): number {
  return stepsFor(features).findIndex((step) => step.slug === slug);
}

export const stepPath = (slug: StepSlug) => `/onboarding/${slug}`;

export function stepInfo(slug: StepSlug, features?: FeaturesOut | null): StepInfo | null {
  const steps = stepsFor(features);
  const index = steps.findIndex((step) => step.slug === slug);
  if (index === -1) return null;
  const next = steps[index + 1];
  return {
    ...steps[index],
    index,
    progress: steps.length > 1 ? index / (steps.length - 1) : 0,
    nextPath: next ? stepPath(next.slug) : "/me",
  };
}

/** The progress bar of one step, with the optional round included when it exists. */
export function progressFor(slug: StepSlug, features?: FeaturesOut | null): number {
  return stepInfo(slug, features)?.progress ?? 0;
}
