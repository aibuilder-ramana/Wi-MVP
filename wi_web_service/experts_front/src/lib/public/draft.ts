// The question a visitor typed on an expert's public page, handed to the chat in the user
// app through this browser tab's storage, never the address (owner, 2026-12-19: a question
// can be personal; addresses end up in history, logs and the sign-up link). Same key in
// experts_front/src/lib/public/draft.ts and user_front/src/lib/expertDraft.ts.
const KEY = "wi.expert_draft";
const MAX_CHARS = 1000;

// `name`: the expert's name, for the sign-in box ("Send your question to Ramana").
type Draft = { expert: string; name: string; text: string; at: number };

/** Keeps the question for the chat with this expert (their page name or id). */
export function saveDraft(expert: string, name: string, text: string): void {
  try {
    const draft: Draft = { expert, name, text: text.slice(0, MAX_CHARS), at: Date.now() };
    window.sessionStorage.setItem(KEY, JSON.stringify(draft));
  } catch { /* storage off: the chat opens with an empty box */ }
}
