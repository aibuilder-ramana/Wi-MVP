// Typed calls to /api/me/expert/twin (X04). One function per endpoint; no UI
// logic here (the training flow lives in src/lib/twin/store.ts).
import { apiFetch, apiJson } from "./client";

export type Grounding = "sources" | "teaching" | "general";
export type CorrectionOrigin = "train_pick" | "train_challenge" | "chat_correct";

export interface TrainingQuestion {
  id: string;
  text: string;
}

export interface TrainingAnswer {
  id: string;
  text: string;
  grounding: Grounding;
}

export interface PickOut {
  example_id: string | null;
  needs_correction: boolean;
}

export interface ChallengeOut {
  challenge_id: string;
  question: string;
  text: string;
  grounding: Grounding;
  used_source_ids: string[];
}

export interface VerdictOut {
  example_id: string | null;
  needs_correction: boolean;
}

export interface Conflict {
  source_id: string;
  title: string | null;
  snippet: string;
}

export interface CorrectOut {
  example_id: string;
  proposed_rule: string | null;
  conflicts: Conflict[];
}

export interface KnowledgeRule {
  id: string;
  text: string;
  origin: string;
  example_id: string | null;
}

export interface KnowledgeExample {
  id: string;
  kind: string;
  question: string;
  answer: string;
  explanation: string | null;
  stars: number | null;
  origin: string;
}

export interface LearnedPoint {
  id: string;
  text: string;
  status: "pending" | "kept" | "dropped";
  position: number;
}

export interface KnowledgeSource {
  id: string;
  kind: "link" | "file" | "video" | "profile";
  role: "own" | "reference";
  url: string | null;
  title: string | null;
  status: "reading" | "review" | "active" | "failed" | "removed";
  learned: LearnedPoint[];
}

export interface KnowledgeProfile {
  profile?: Record<string, unknown>;
  about_you?: string | null;
  source?: { kind?: string; file_name?: string | null; linkedin_url?: string | null } | null;
}

export interface KnowledgeOut {
  rules: KnowledgeRule[];
  examples: KnowledgeExample[];
  sources: KnowledgeSource[];
  profile: KnowledgeProfile;
  count: number;
}

export async function getTrainingQuestions(): Promise<TrainingQuestion[]> {
  const out = await apiFetch<{ questions: TrainingQuestion[] }>("/api/me/expert/twin/train/questions");
  return out.questions;
}

export async function getTrainingAnswers(questionId: string): Promise<TrainingAnswer[]> {
  const out = await apiJson<{ answers: TrainingAnswer[] }>(
    "/api/me/expert/twin/train/answers", "POST", { question_id: questionId },
  );
  return out.answers;
}

export async function pickAnswers(questionId: string, correct: string[], best?: string): Promise<PickOut> {
  return apiJson<PickOut>("/api/me/expert/twin/train/pick", "POST", {
    question_id: questionId, correct, best,
  });
}

export async function challengeTwin(question: string, clientId: string): Promise<ChallengeOut> {
  return apiJson<ChallengeOut>("/api/me/expert/twin/train/challenge", "POST", {
    question, client_id: clientId,
  });
}

export async function verdict(challengeId: string, clientId: string, ok: boolean, stars?: number): Promise<VerdictOut> {
  return apiJson<VerdictOut>("/api/me/expert/twin/train/verdict", "POST", {
    challenge_id: challengeId, client_id: clientId, ok, stars,
  });
}

export async function correct(body: {
  question: string;
  wrong_answer?: string;
  right_answer: string;
  why?: string;
  origin: CorrectionOrigin;
  client_id: string;
  chat_message_id?: string;
  question_id?: string;
}): Promise<CorrectOut> {
  return apiJson<CorrectOut>("/api/me/expert/twin/train/correct", "POST", body);
}

export async function getKnowledge(): Promise<KnowledgeOut> {
  return apiFetch<KnowledgeOut>("/api/me/expert/twin/knowledge");
}

export async function deleteKnowledge(): Promise<void> {
  return apiJson<void>("/api/me/expert/twin/knowledge", "DELETE");
}

export async function createRule(text: string, exampleId?: string): Promise<void> {
  await apiJson<unknown>("/api/me/expert/twin/rules", "POST", { text, example_id: exampleId });
}
