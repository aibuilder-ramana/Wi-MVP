// The question a visitor typed on an expert's public page, handed to the chat in the user
// app through this browser tab's storage, never the address (owner, 2026-12-19: a question
// can be personal; addresses end up in history, logs and the sign-up link). Same key in
// experts_front/src/lib/public/draft.ts and user_front/src/lib/expertDraft.ts.
const KEY = "wi.expert_draft";
const MAX_AGE_MS = 30 * 60 * 1000;
const MAX_CHARS = 1000;

type Draft = { expert: string; text: string; at: number };

/** The question saved for this chat: for this expert (their page name), or any fresh one
 *  when only the chat is known (after the redirect to an existing chat). */
export function readDraft(expert?: string): string {
  try {
    const raw = JSON.parse(window.sessionStorage.getItem(KEY) ?? "null") as Partial<Draft> | null;
    if (!raw || typeof raw.text !== "string" || typeof raw.at !== "number") return "";
    if (Date.now() - raw.at > MAX_AGE_MS || (expert && raw.expert !== expert)) return "";
    return raw.text.slice(0, MAX_CHARS);
  } catch {
    return "";
  }
}

/** Once a message is sent: a reload never brings the question back. */
export function clearDraft(): void {
  try { window.sessionStorage.removeItem(KEY); } catch { /* nothing kept */ }
}
