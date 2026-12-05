// The expert onboarding draft. This is the shape the front builds up step by
// step; it later becomes the contract for the backend (successor of
// wi-mvp/martin-doc/plan-v0.md). Keep it honest: only what screens really use.

export type SourceKind = "linkedin" | "resume";

/** From Google sign-in (mocked in the demo). */
export type Identity = {
  firstName: string;
  lastName: string;
  email: string;
  city?: string;
};

/** What the AI reads before "Tell us about you". */
export type Source = {
  kind: SourceKind;
  /** LinkedIn profile URL, when kind = "linkedin". */
  linkedinUrl?: string;
  /** Résumé file name, when kind = "resume". */
  fileName?: string;
  /** Normalized plain text of the profile or résumé, sent to the AI. */
  text: string;
};

/** "Tell us about you": the AI's ideas and what the expert said. */
export type AboutYou = {
  /** "Ideas you can mention". Display only — not tappable. */
  ideas: string[];
  answer: string;
  inputMode: "voice" | "text" | null;
  skipped: boolean;
};

export type ProfileDraft = {
  headline: string;
  about: string;
  city: string;
  yearsExperience: number | null;
  /** Their profession: what Wi matches them on first. */
  expertise: string[];
  /** Side knowledge and passions found in what they said or their profile
   *  ("décortiquer"): also used for matching and by the twin. */
  extras: string[];
};

export type TwinAnswer = {
  question: string;
  /** null until asked (or after the profile changed). */
  answer: string | null;
  /** true when the expert typed the question themselves. */
  custom: boolean;
  /** The expert's review of the current answer. */
  verdict: "right" | null;
  /** What the expert said the twin should say instead. Kept even when the
   *  answer is regenerated: it's the expert's own words about themselves. */
  correction: string;
};

export type TwinPreview = {
  qa: TwinAnswer[];
  /** The expert validated their twin. */
  approved: boolean;
};

/** INR for experts in India (+91), USD in the US (+1). */
export type Currency = "INR" | "USD";

/** One consultation the expert offers. Free duration, price in their market's currency. */
export type Offering = {
  id: string;
  durationMinutes: number;
  /** Whole rupees or whole dollars. */
  price: number;
  currency: Currency;
};

/**
 * One expertise the AI found in the profile, named with Wi's taxonomy
 * (src/lib/verification/taxonomy.ts; API contract §5.11). Facts for the
 * matching engine, which decides who to recommend (decision log D10).
 */
export type Expertise = {
  /** Taxonomy domain id, or a new slug. */
  domain: string;
  /** Taxonomy expertise id, or a new slug ("pediatrician"). */
  expertise: string;
  /** known: in Wi's taxonomy. new: the AI named it; Wi's team reviews it. */
  taxonomy: "known" | "new";
  /** In their words, for the UI: "Small-animal vet". */
  title: string;
  /** The profile's expertise pills this one backs. */
  covers: string[];
  /** proposed by the AI → the expert says it isn't theirs (not_me). */
  status: "proposed" | "confirmed" | "not_me";
  credential: CredentialStatus;
  /** What the expert gave Wi to look it up (public register data). */
  credentialInfo: CredentialInfo | null;
  /** Why Wi couldn't confirm it, in plain words. */
  credentialNote?: string;
};

/** What the AI returns for one expertise (POST /api/ai/expertises). */
export type ExpertiseProposal = Pick<Expertise, "domain" | "expertise" | "taxonomy" | "title" | "covers">;

export type CredentialStatus =
  /** A real-person check is enough for this expertise. */
  | "not_required"
  /** Needed, not sent yet. */
  | "missing"
  /** Sent; Wi's team looks it up by hand (v1). */
  | "pending"
  | "verified"
  /** Wi couldn't confirm it: the expert can send it again. */
  | "rejected"
  /** A new expertise: Wi hasn't decided yet whether it needs one. */
  | "unclassified";

/** Public register data, not an ID number. */
export type CredentialInfo = { register: string; number: string };

/**
 * v1: a real-person check (a photo of a government ID, checked for being
 * genuine in real time), plus a credential for each expertise that needs one.
 * Wi stores results and register numbers, never ID numbers.
 */
export type Verification = {
  identity: "none" | "verified";
  expertises: Expertise[];
  /** The profile the expertises were read from (headline + expertise). When
   *  the profile changes, they're read again. "" = not read yet. */
  expertisesFor: string;
};

/**
 * Where earnings go. Only a masked label is kept (e.g. "UPI · ar•••@okbank",
 * "Bank · ••••4321"): raw account numbers, PAN or SSN never live in Wi
 * (in the US the payout provider collects them).
 */
export type Payout = { type: "upi" | "bank" | "provider"; label: string };

/**
 * How Wi found and invited this expert (cold outreach): a client asked Wi for
 * help, Wi had nobody close enough, so it looked for experts online, drafted
 * a profile from their public info and messaged them with what they could
 * earn. null = they signed up on their own.
 */
export type Invite = {
  id: string;
  /** Where Wi found them: "LinkedIn", "a coaching forum"… */
  foundOn: string;
  channel: "whatsapp" | "email";
  /** The requests that triggered the invite. */
  demand: { topic: string; people: number; city: string };
};

export type ExpertDraft = {
  /** Demo persona this draft was seeded from (dev only). */
  personaId: string | null;
  /** Set when they joined from Wi's invitation (skips finding their profile). */
  invite: Invite | null;
  phone: string;
  identity: Identity | null;
  source: Source | null;
  aboutYou: AboutYou | null;
  profile: ProfileDraft | null;
  twin: TwinPreview | null;
  offerings: Offering[];
  /** Set at the end of the onboarding (the profile is ready, not yet shown). */
  onboarded: boolean;
  verification: Verification;
  payout: Payout | null;
};

export const emptyVerification: Verification = {
  identity: "none",
  expertises: [],
  expertisesFor: "",
};

export const emptyDraft: ExpertDraft = {
  personaId: null,
  invite: null,
  phone: "",
  identity: null,
  source: null,
  aboutYou: null,
  profile: null,
  twin: null,
  offerings: [],
  onboarded: false,
  verification: emptyVerification,
  payout: null,
};
