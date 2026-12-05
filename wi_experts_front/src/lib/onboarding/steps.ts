// Order of the onboarding. The server's next_action decides how far the
// expert can go; this list only places the screens and the progress bar.
// Each step has its own app/onboarding/<slug>/page.tsx.

export const steps = [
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

export type StepSlug = (typeof steps)[number]["slug"];

export const stepIndex = (slug: StepSlug) => steps.findIndex((step) => step.slug === slug);

export const stepPath = (slug: StepSlug) => `/onboarding/${slug}`;

export function stepInfo(slug: StepSlug) {
  const index = stepIndex(slug);
  if (index === -1) return null;
  const next = steps[index + 1];
  return {
    ...steps[index],
    index,
    /** For ScreenHeader: 0 on the first step, 1 on the last. */
    progress: index / (steps.length - 1),
    nextPath: next ? stepPath(next.slug) : "/me",
  };
}
