// Wi's expert taxonomy: domain → expertise (decision log D2, D8, D10, D12).
//
// Its job is to NAME experts the same way so the matching engine can use them.
// It doesn't decide who gets recommended for what: the expert side hands the
// engine facts (expertise, real person verified, credential verified or not)
// and the engine decides (D10).
//
// - `recruiting`: whether we go out looking for these experts in v1 (D2, D5,
//   D12). Operations only: it never changes how an expert is stored, verified
//   or handed to the engine.
// - `credential`: what proves it, per market, when the expertise needs one
//   (D3). Source: docs/expertise-credentials.md. Keep both in sync.
// - Anything the AI finds outside this list is stored as a "new" expertise for
//   our review (the backend keeps it the same way).
//
// The backend keeps this list as data (API contract §5.11); this file is the
// demo's copy.
import type { CountryId } from "@/lib/onboarding/phone";

export type Market = CountryId;

export type DomainId = "education" | "pet_care" | "financial_planning" | "taxes" | "non_critical_health";

export const domains: Record<DomainId, string> = {
  education: "Education",
  pet_care: "Pet care",
  financial_planning: "Financial planning",
  taxes: "Taxes",
  non_critical_health: "Non-critical health",
};

/** What the expert gives Wi so we can look the credential up by hand (v1). */
export type CredentialSpec = {
  /** Where it's registered: the expert picks one or types another. */
  registers: string[];
  /** "Registration number", "CRD number"… */
  numberLabel: string;
  /** Plain words: what Wi checks. */
  what: string;
};

export type ExpertiseSpec = {
  id: string;
  domain: DomainId;
  name: string;
  /** For the AI: what belongs here and what doesn't. */
  describe: string;
  recruiting: boolean;
  /** null: a real-person check is enough. */
  credential: Record<Market, CredentialSpec> | null;
};

export const expertises: ExpertiseSpec[] = [
  {
    id: "education_consultant",
    domain: "education",
    name: "Education consultant",
    describe:
      "Guides families on a child's school path: choosing a school, board or subjects, study habits and plans, exams to aim for, college or university applications.",
    recruiting: true,
    credential: null,
  },
  {
    id: "career_coach",
    domain: "education",
    name: "Career coach",
    describe:
      "Helps young people choose a career path and adults change theirs: career direction, job search, interviews, CVs, salary negotiation, returning to work.",
    recruiting: true,
    credential: null,
  },
  {
    id: "early_childhood",
    domain: "education",
    name: "Early childhood educator",
    describe: "Works with young children and their parents: kindergarten, pre-school, toddler routines and behaviour, school readiness.",
    recruiting: false,
    credential: null,
  },
  {
    id: "veterinarian",
    domain: "pet_care",
    name: "Veterinarian",
    describe: "A qualified vet: pet health, symptoms and behaviour changes, nutrition by age and breed, check-ups and vaccines.",
    recruiting: true,
    credential: {
      in: {
        registers: ["State Veterinary Council", "Indian Veterinary Practitioners' Register (VCI)"],
        numberLabel: "Registration number",
        what: "Your registration as a veterinary practitioner, looked up in the council's register.",
      },
      us: {
        registers: ["State veterinary board"],
        numberLabel: "Licence number and state",
        what: "Your state veterinary licence, looked up on the board's site.",
      },
    },
  },
  {
    id: "dog_walker",
    domain: "pet_care",
    name: "Dog walker",
    describe: "Walks and exercises dogs; may also pet-sit.",
    recruiting: false,
    credential: null,
  },
  {
    id: "financial_planner",
    domain: "financial_planning",
    name: "Financial planner",
    describe:
      "Gives financial planning or investment advice: saving, investing, paying off debt, buying a home, funding education, retirement.",
    recruiting: true,
    credential: {
      in: {
        registers: ["SEBI (Investment Adviser)"],
        numberLabel: "SEBI registration number",
        what: "Your SEBI registration as an Investment Adviser, looked up in SEBI's list.",
      },
      us: {
        registers: ["SEC / state (IAPD)"],
        numberLabel: "CRD number",
        what: "Your registration as an investment adviser representative, looked up on IAPD.",
      },
    },
  },
  {
    id: "tax_expert",
    domain: "taxes",
    name: "Tax expert",
    describe:
      "Advises on taxes: filing returns, deductions and credits, salaried, self-employed or several sources of income, tax planning through the year.",
    recruiting: true,
    credential: {
      in: {
        registers: ["ICAI (Chartered Accountant)", "GST practitioner enrolment"],
        numberLabel: "Membership or enrolment number",
        what: "Your ICAI membership or GST practitioner enrolment, looked up in the official register.",
      },
      us: {
        registers: ["State board of accountancy (CPA)", "IRS (Enrolled Agent)", "State bar (tax attorney)"],
        numberLabel: "Licence or enrolment number",
        what: "Your CPA licence, Enrolled Agent status or bar membership, looked up at the source.",
      },
    },
  },
  {
    id: "nutrition",
    domain: "non_critical_health",
    name: "Nutrition coach",
    describe:
      "General nutrition guidance for healthy people: eating habits, meal planning, weight. Not treating a medical condition.",
    recruiting: true,
    credential: null,
  },
  {
    id: "personal_trainer",
    domain: "non_critical_health",
    name: "Personal trainer",
    describe: "Coaches exercise: strength, mobility, fitness routines, getting back into training.",
    recruiting: true,
    credential: null,
  },
];

export const expertiseById = (id: string) => expertises.find((e) => e.id === id) ?? null;

/** "early_childhood" → "Early childhood educator"; a new one by its slug. */
export const domainName = (id: string) => domains[id as DomainId] ?? humanize(id);

const humanize = (slug: string) => slug.charAt(0).toUpperCase() + slug.slice(1).replace(/_/g, " ");

/** Lowercase, underscores: the backend normalises new slugs the same way so
 *  the same new expertise from two experts lands on one row. */
export const toSlug = (s: string) =>
  s
    .toLowerCase()
    .trim()
    .replace(/[^a-z0-9]+/g, "_")
    .replace(/^_+|_+$/g, "")
    .slice(0, 60);
