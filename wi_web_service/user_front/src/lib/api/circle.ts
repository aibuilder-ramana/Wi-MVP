// Typed calls to Circle Intelligence (wi_web_service/api/circle.py): who in
// the user's network knows what. One function per endpoint; no UI logic.
import { apiFetch, apiJson } from "./client";

export type CircleSummary = {
  key: string;
  label: string;
  color: string;
  tint: string;
  count: number;
  avg_tie: number;
  top_topics: string[];
};

export type CircleOverview = { total_people: number; on_wi_count: number; circles: CircleSummary[] };

export type CirclePerson = {
  id: string;
  name: string;
  initial: string;
  role: string;
  circle: string;
  circle_label: string;
  tie_label: string;
  last_contact: string | null;
  dormant: boolean;
  on_wi: boolean;
  top_topics: { topic_id: string; label: string; score: number; kind: string }[];
};

export type CircleAskRow = { rank: number; id: string; name: string; initial: string; circle: string; circle_label: string; line: string };
export type CircleAsk = { matched: boolean; topics: string[]; results: CircleAskRow[] };

export type CircleTopic = {
  topic_id: string;
  topic: string;
  kind: string;
  score: number | null;
  disputed: boolean;
  claim: string;
  evidence_count: number;
};

export type CirclePersonDetail = {
  id: string;
  name: string;
  initial: string;
  role: string;
  circle: string;
  circle_label: string;
  circle_source: string;
  on_wi: boolean;
  tie_label: string;
  last_contact: string | null;
  channels: string;
  topics: CircleTopic[];
  knows: { id: string; name: string; initial: string; circle: string }[];
};

export function getCircleOverview(): Promise<CircleOverview> {
  return apiFetch<CircleOverview>("/api/circle/overview");
}

export function getCirclePeople(params: { circle?: string; q?: string; offset?: number }): Promise<{ total: number; people: CirclePerson[] }> {
  const query = new URLSearchParams({ limit: "40", offset: String(params.offset ?? 0) });
  if (params.circle) query.set("circle", params.circle);
  if (params.q) query.set("q", params.q.slice(0, 100));
  return apiFetch(`/api/circle/people?${query.toString()}`);
}

export function askCircle(question: string): Promise<CircleAsk> {
  return apiJson<CircleAsk>("/api/circle/ask", "POST", { question });
}

export function getCirclePerson(id: string): Promise<CirclePersonDetail> {
  return apiFetch<CirclePersonDetail>(`/api/circle/person/${encodeURIComponent(id)}`);
}

export function disputeTopic(personId: string, topicId: string, disputed: boolean): Promise<CirclePersonDetail> {
  return apiJson<CirclePersonDetail>(
    `/api/circle/person/${encodeURIComponent(personId)}/topic/${encodeURIComponent(topicId)}/dispute`,
    "POST",
    { disputed },
  );
}
