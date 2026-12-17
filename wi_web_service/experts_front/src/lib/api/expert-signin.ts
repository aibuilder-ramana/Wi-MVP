// The public expert sign-in config (wi_web_service/auth/expert_signin.py).
// It is the one flag source available before there is a session, so the
// guard and the entry screens read it once on startup.
import { apiFetch } from "./client";

export interface ExpertSigninConfig {
  /** EXPERT_ONBOARDING_V2_ENABLED: the short, Google-only onboarding (D42). */
  onboarding_v2: boolean;
  /** False when the Google sign-in is off: keep the button disabled. */
  signin_available: boolean;
  /** EXPERT_ONBOARDING_V3_ENABLED (with v2): sign-up is the user app's /expert-signup. */
  onboarding_v3?: boolean;
}

export function getExpertSigninConfig(): Promise<ExpertSigninConfig> {
  return apiFetch<ExpertSigninConfig>("/auth/expert-google/config", { cache: "no-store" });
}
