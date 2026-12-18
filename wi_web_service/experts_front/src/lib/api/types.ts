// The server's /api/me/expert contract, exactly as it comes (snake_case).
// Copied from wi-mvp/wi_expert/expert_onboarding/schemas.py; the code
// there is the source of truth. Everything the front stores about an expert
// is derived from this and lives on the server.

export type Market = "IN" | "US";
export type Currency = "INR" | "USD";
export type Lifecycle = "onboarding" | "registered" | "silver" | "gold" | "blocked";

export type NextAction =
  | "connect_google"
  | "add_source"
  | "about_you"
  | "main_expertise"
  | "review_profile"
  | "set_offerings"
  | "complete"
  | "verify_identity"
  | "wait_identity"
  | "add_payout"
  | "wait_payout"
  | "none";

export type ConsentKind = "terms" | "privacy_notice" | "id_check" | "voice";

export type CredentialStatus =
  | "not_required"
  | "missing"
  | "pending"
  | "verified"
  | "rejected"
  | "unclassified";

export type ExpertiseStatus = "proposed" | "confirmed" | "not_me";

export interface IdentityOut {
  first_name: string;
  last_name: string | null;
  email: string;
  avatar_url: string | null;
}

export interface SourceOut {
  kind: "linkedin" | "resume";
  linkedin_url: string | null;
  file_name: string | null;
  text_chars: number;
  updated_at: string;
}

export interface AboutYouOut {
  ideas: string[];
  answer: string;
  input_mode: "voice" | "text" | null;
  skipped: boolean;
  /** v2: named after skipping About you. */
  main_expertise: string[];
  /** v3: what the one search found, as the expert approved it (Edit profile edits it). */
  details?: AboutDetails | null;
}

export interface LinkOut { url: string; label: string; title: string }

export interface AboutDetails {
  summary: string; headline: string; location: string; experience: string[]; education: string[];
  skills: string[]; certifications: string[]; public_profiles: LinkOut[];
}

export interface ProfileOut {
  headline: string;
  about: string;
  city: string;
  years_experience: number | null;
  expertise: string[];
  extras: string[];
  generated_at: string | null;
  edited_at: string | null;
}

export interface OfferingOut {
  id: string;
  duration_minutes: number;
  price_minor: number;
  currency: Currency;
}

export interface PriceSuggestion {
  duration_minutes: number;
  price_minor: number;
}

export interface PricingOut {
  currency: Currency;
  hourly_minor: number;
  suggestions: PriceSuggestion[];
}

export interface IdentityCheckOut {
  status: "none" | "pending" | "verified" | "failed";
  document: string | null;
  failure: string | null;
  attempts_left: number;
  checked_at: string | null;
}

export interface ConsentOut {
  kind: ConsentKind;
  version: string;
  accepted_at: string;
  revoked_at: string | null;
}

export interface CredentialRule {
  registers: string[];
  number_label: string;
  what: string;
  file_accepted: boolean;
}

export interface CredentialOut {
  register_name: string;
  registration_number: string;
  name_on_register: string | null;
  has_file: boolean;
  submitted_at: string;
}

export interface ExpertiseOut {
  domain: string;
  expertise: string;
  taxonomy_status: "known" | "new";
  title: string;
  covers: string[];
  status: ExpertiseStatus;
  credential: CredentialStatus;
  credential_note: string | null;
  credential_rule: CredentialRule | null;
  submitted: CredentialOut | null;
}

export interface FeaturesOut {
  /** EXPERT_ONBOARDING_V2_ENABLED: the short, Google-only onboarding (D42). */
  onboarding_v2: boolean;
  /** EXPERT_TWIN_TRAINING_ENABLED: the optional onboarding round (X10). */
  twin_training: boolean;
  /** EXPERT_CALENDAR_ENABLED: the four-tab bar and Calendar (D29/D30). */
  calendar: boolean;
  /** EXPERT_TWIN_SOURCES_ENABLED: "Add a source" in the Twin menu. */
  sources: boolean;
  /** FEATURE_GOOGLE_CONNECTORS_ENABLED: offer to connect Google Calendar. */
  google_calendar: boolean;
}

export interface ExpertOut {
  id: string;
  market: Market;
  lifecycle: Lifecycle;
  bookable: boolean;
  blocked: boolean;
  next_action: NextAction;
  features: FeaturesOut;
  identity: IdentityOut | null;
  source: SourceOut | null;
  about_you: AboutYouOut | null;
  profile: ProfileOut | null;
  offerings: OfferingOut[];
  pricing: PricingOut;
  identity_check: IdentityCheckOut;
  payout_account: null;
  created_at: string;
  registered_at: string | null;
  silver_at: string | null;
  gold_at: string | null;
  consents: ConsentOut[];
  expertises: ExpertiseOut[];
  /** v2: the LinkedIn URLs guessed from the Google name, only while add_source. */
  linkedin_guesses: string[];
  /** v3: the sign-up's answers; the links the expert kept are on the public page. */
  onboarding?: { links: LinkOut[]; links_found: LinkOut[] } | null;
  /** The public page by name: /experts/p/<public_slug> (2026-12-18). */
  public_slug?: string | null;
}

export interface ExpertSummaryOut {
  id: string;
  lifecycle: Lifecycle;
  bookable: boolean;
  next_action: NextAction;
}

export interface MeResponse {
  name: string | null;
  avatar_url: string | null;
  phone_number: string | null;
  icloud_email: string | null;
  reply_channel: string;
  preferences: Record<string, unknown>;
  timezone: string | null;
  expert: ExpertSummaryOut | null;
}

// --- Request bodies ---------------------------------------------------------

export interface ConsentIn {
  kind: ConsentKind;
  version: string;
}

export interface IdentityIn {
  first_name: string;
  last_name?: string | null;
}

export interface ProfileIn {
  headline?: string;
  about?: string;
  city?: string;
  years_experience?: number | null;
  expertise?: string[];
  extras?: string[];
}

export interface OfferingIn {
  duration_minutes: number;
  price_minor: number;
  currency: Currency;
}

export interface UpdateExpertIn {
  identity?: IdentityIn;
  profile?: ProfileIn;
  offerings?: OfferingIn[];
}

export interface AboutYouIn {
  answer: string;
  input_mode: "voice" | "text" | null;
  skipped: boolean;
}

export interface CredentialIn {
  register_name: string;
  registration_number: string;
  name_on_register?: string | null;
}
