// Versions of the legal texts in force. Must match rules.CURRENT_CONSENTS in
// wi-mvp/wi_web_service/expert_onboarding/rules.py; bump both together.
export const CONSENT_VERSIONS = {
  terms: "2026-12-01",
  privacy_notice: "2026-12-01",
  id_check: "2026-12-01",
  voice: "2026-12-01",
} as const;

export type ConsentVersionKind = keyof typeof CONSENT_VERSIONS;
