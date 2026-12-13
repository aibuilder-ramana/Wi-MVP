// What Wi checks about an expert, and where the expert stands (v1, the MVP:
// docs/ux/decisiones.md › "Alcance de la v1"; decision log D3, D10).
//
//   registered ──► silver ───────────────► gold
//   (onboarded)    real person verified:    payout details verified:
//                  bookable; their fees     fees paid out right after
//                  wait at the payment      each consultation
//                  provider (Razorpay /
//                  Stripe; Wi never holds
//                  money)
//
// On the side, per expertise: the ones that need a credential (vet, financial
// planner, tax expert) carry its status. It doesn't change the lifecycle: the
// matching engine reads it and only presents the expert as, say, a vet once
// it's verified (D10).
import { parsePhone } from "@/lib/onboarding/phone";
import type { ExpertDraft, Expertise, ExpertiseProposal, ProfileDraft } from "@/lib/onboarding/types";
import { expertiseById, type CredentialSpec, type Market } from "./taxonomy";

export type { Market } from "./taxonomy";

/** The market follows the login number: +91 India, +1 US. */
export const marketOf = (d: ExpertDraft): Market => parsePhone(d.phone).country.id;

/** The real-person check (not a fake profile, not a bot). Wi's answer of
 *  2026-12-01: a photo of a government ID, checked for being genuine at a few
 *  cents per expert (e.g. an AI model); Wi stores only the result. Method and
 *  vendor still to research, per market. */
export const realPersonCheck: Record<Market, { what: string; need: string[]; minutes: number }> = {
  in: {
    what: "A photo of your government ID",
    need: ["A government ID: Aadhaar, PAN card, passport or driving licence", "Your phone's camera, or a clear photo of it"],
    minutes: 2,
  },
  us: {
    what: "A photo of your government ID",
    need: ["A government ID: driver's license, state ID or passport", "Your phone's camera, or a clear photo of it"],
    minutes: 2,
  },
};

/** What proves this expertise's credential in the expert's market (null: none needed). */
export function credentialFor(d: ExpertDraft, e: Pick<Expertise, "expertise" | "taxonomy">): CredentialSpec | null {
  if (e.taxonomy !== "known") return null;
  return expertiseById(e.expertise)?.credential?.[marketOf(d)] ?? null;
}

/** A fresh expertise from the AI's proposal: does it need a credential here? */
export function fromProposal(d: ExpertDraft, p: ExpertiseProposal): Expertise {
  const credential = p.taxonomy === "new" ? "unclassified" : credentialFor(d, p) ? "missing" : "not_required";
  return { ...p, status: "proposed", credential, credentialInfo: null };
}

/** The profile the expertises are read from. */
export const profileKey = (p: ProfileDraft | null) => (p ? `${p.headline}|${p.expertise.join(",")}` : "");

/** The AI has read the current profile for expertises. */
export const expertisesKnown = (d: ExpertDraft) =>
  d.verification.expertisesFor !== "" && d.verification.expertisesFor === profileKey(d.profile);

/** The expert's expertises, minus the ones they said aren't theirs. */
export const activeExpertises = (d: ExpertDraft) => d.verification.expertises.filter((e) => e.status !== "not_me");

/** Credentials the expert still has to send: needed and missing, or rejected. */
export const credentialsToDo = (d: ExpertDraft) =>
  activeExpertises(d).filter((e) => e.credential === "missing" || e.credential === "rejected");

/** Verified by Wi = a real person. */
export const isVerified = (d: ExpertDraft) => d.verification.identity === "verified";

/** Internal lifecycle (Wi's CRM states). Never shown to clients: they only
 *  see "Verified by Wi". "unregistered" (found and contacted by Wi, not
 *  joined yet) lives in the backend only. */
export type Lifecycle = "registered" | "silver" | "gold";

export function lifecycleOf(d: ExpertDraft): Lifecycle {
  if (!isVerified(d)) return "registered";
  return d.payout ? "gold" : "silver";
}

export type Stage =
  /** The real-person check is still to do. */
  | "verify"
  /** Verified and bookable; their fees wait at the payment provider until
   *  they add payout details. */
  | "payout"
  /** All set. */
  | "done";

export function stageOf(d: ExpertDraft): Stage {
  if (!isVerified(d)) return "verify";
  return d.payout ? "done" : "payout";
}

/**
 * DEMO ONLY: what the real backend will count (requests in this expert's
 * field that Wi couldn't send to them because they aren't verified). The
 * amount uses their own 30-minute price (or their first offering).
 */
export function demoMissedDemand(d: ExpertDraft) {
  const topic = d.profile?.expertise[0];
  const offering = d.offerings.find((o) => o.durationMinutes === 30) ?? d.offerings[0];
  if (!topic || !offering) return null;
  const people = 2 + ((d.identity?.firstName.length ?? 1) % 3);
  return { people, topic, price: offering.price, currency: offering.currency, total: people * offering.price };
}
