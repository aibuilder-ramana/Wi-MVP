"use client";
// Wi's clarifying questions, asked just above the message box one at a time,
// the way Claude asks its questions (owner, 2026-12-29): the chat keeps a
// short line, the panel holds the choices. Pick one or more choices (owner,
// 2026-12-29: "user can select multiple options") and/or type your own, go
// back, skip any; Send answers sends them
// as one message, the same text as before, so Wi rebuilds the full question
// from them (wi_super_root agent/clarify/question.py complete_question).
// No Next button (owner, 2026-12-30): picking a choice, or Enter after typing, moves to
// the next question by itself; the numbers on top go to any question; Send answers is
// on the last question only.
import { useEffect, useRef, useState } from "react";
import { CheckIcon, ChevronDownIcon, ChevronLeftIcon, CloseIcon, cn } from "@/components/ui";
import type { WiButton } from "@/lib/api/wi";

// Wi's questions arrive as text (QUESTIONS_INTRO, then "N. question (option /
// option)" lines). Read from the text, they come back with the history after a reload.
const QUESTIONS_INTRO = "To get this right for you, a few quick questions:";

export type Question = { ask: string; options: string[] };

export function parseQuestions(text: string): Question[] | null {
  const lines = text.split("\n").map((l) => l.trim());
  if (lines[0] !== QUESTIONS_INTRO) return null;
  const questions: Question[] = [];
  for (const line of lines.slice(1)) {
    if (!line) break;
    const body = line.replace(/^\d+\.\s*/, "");
    const match = body.match(/^(.*?)\s*\(([^()]*)\)\s*$/);
    questions.push(match ? { ask: match[1], options: match[2].split(" / ").map((o) => o.trim()).filter(Boolean) }
                         : { ask: body, options: [] });
  }
  return questions.length ? questions : null;
}

/** A likely-answer button (the open item's option buttons): the panel's choices stand in for them. */
export const isOptionButton = (b: WiButton) => /^oi:[^:]+:o[a-c]$/.test(b.id);
export const isClarifySkipButton = (b: WiButton) => /^oi:[^:]+:s$/.test(b.id) && b.title === "Just suggest";

/** The answers as one message: one line per answered question. */
export function answersText(questions: Question[], answers: string[]): string {
  const parts = questions.map((_, i) => [i, answers[i]?.trim() ?? ""] as const).filter(([, a]) => a);
  if (questions.length === 1) return parts[0]?.[1] ?? "";
  return parts.map(([i, a]) => `${i + 1}. ${a}`).join("\n");
}

/** In the chat: what Wi asked, as a short line (answered or not). */
export function AskedLine({ questions, waiting, who = "Wi" }: { questions: Question[]; waiting: boolean; who?: string }) {
  const [open, setOpen] = useState(false);
  const count = questions.length === 1 ? "a question" : `${questions.length} questions`;
  return (
    <div className="flex max-w-[560px] flex-col gap-2">
      <button type="button" onClick={() => setOpen((o) => !o)} aria-expanded={open}
              className="flex items-center gap-1.5 self-start rounded-md text-left text-[15px] leading-6 text-ink hover:text-text-secondary">
        {waiting ? `Tell ${who} a little more to tailor the answer — answer below.` : `${who} asked ${count}.`}
        <ChevronDownIcon size={15} className={cn("shrink-0 text-text-muted transition-transform", open && "rotate-180")} />
      </button>
      {open && (
        <ol className="m-0 flex flex-col gap-1 pl-5 text-[14px] leading-[21px] text-text-secondary">
          {questions.map((q) => <li key={q.ask}>{q.ask}</li>)}
        </ol>
      )}
    </div>
  );
}

/** Above the message box: one question at a time. */
export function ClarifyPanel({ questions, disabled, onSubmit, onSkip, who = "Wi" }: {
  questions: Question[]; disabled: boolean; onSubmit: (text: string) => void; onSkip?: () => void; who?: string;
}) {
  const [at, setAt] = useState(0);
  // Per question: the choices picked (any number, in the order shown) and what they typed.
  const [picked, setPicked] = useState<string[][]>(() => questions.map(() => []));
  const [typed, setTyped] = useState<string[]>(() => questions.map(() => ""));
  const [hidden, setHidden] = useState(false);

  const answers = questions.map((x, i) =>
    [...x.options.filter((o) => picked[i].includes(o)), typed[i].trim()].filter(Boolean).join(", "));
  const last = at === questions.length - 1;
  const q = questions[at];
  const answered = answers.filter((a) => a.trim()).length;
  const send = () => {
    const text = answersText(questions, answers);
    if (text) onSubmit(text);
  };
  const next = () => (last ? send() : setAt((i) => Math.min(i + 1, questions.length - 1)));

  // After a pick, a short pause so the tick shows, then the next question (not on the last one).
  const advance = useRef<number | undefined>(undefined);
  useEffect(() => () => window.clearTimeout(advance.current), []);
  const pick = (option: string) => {
    const adding = !picked[at].includes(option);
    setPicked((xs) => xs.map((x, j) => (j !== at ? x : x.includes(option) ? x.filter((o) => o !== option) : [...x, option])));
    window.clearTimeout(advance.current);
    if (adding && !last) {
      const from = at;
      advance.current = window.setTimeout(() => setAt((i) => (i === from ? Math.min(i + 1, questions.length - 1) : i)), 350);
    }
  };
  const goTo = (i: number) => {
    window.clearTimeout(advance.current);
    setAt(i);
  };

  if (hidden) {
    return (
      <button type="button" onClick={() => setHidden(false)}
              className="mb-2 flex h-9 items-center gap-2 self-start rounded-pill border border-border-control bg-surface-card px-3.5 text-[13px] font-medium text-ink shadow-card hover:bg-surface-subtle">
        Answer {who}&apos;s questions{answered ? ` · ${answered} of ${questions.length} answered` : ""}
      </button>
    );
  }

  return (
    <section aria-label={`${who}'s questions`}
             className="mb-2 flex max-h-[min(60dvh,460px)] flex-col overflow-hidden rounded-[18px] border border-border-control bg-surface-card shadow-card">
      <header className="flex items-center gap-2 border-b border-border-subtle px-4 py-2.5">
        <span className="shrink-0 text-[13px] font-medium text-ink">Tell me a little more</span>
        {questions.length > 1 ? (
          <nav aria-label="Questions" className="flex min-w-0 flex-1 items-center gap-1 overflow-x-auto">
            {questions.map((x, i) => (
              <button key={x.ask} type="button" onClick={() => goTo(i)} aria-current={i === at ? "step" : undefined}
                      title={x.ask}
                      className={cn("flex h-7 shrink-0 items-center gap-1 rounded-pill px-2.5 text-xs font-medium",
                                    i === at ? "bg-ink text-surface-card" : "text-text-secondary hover:bg-surface-subtle")}>
                {answers[i].trim() && i !== at ? <CheckIcon size={12} /> : null}
                {i + 1}
              </button>
            ))}
            <span className="caption ml-1 hidden shrink-0 text-text-muted sm:inline">Question {at + 1} of {questions.length}</span>
          </nav>
        ) : (
          <span className="flex-1" />
        )}
        <button type="button" aria-label="Hide the questions" title="Hide" onClick={() => setHidden(true)}
                className="flex size-7 shrink-0 items-center justify-center rounded-md text-text-muted hover:bg-surface-subtle hover:text-ink">
          <CloseIcon size={15} />
        </button>
      </header>

      <fieldset key={at} disabled={disabled} className="m-0 flex min-h-0 flex-col gap-3 overflow-y-auto border-0 px-4 pb-3 pt-3.5">
        <legend className="float-left mb-1 w-full p-0 text-[15px] font-medium leading-[22px] text-ink">{q.ask}</legend>
        {q.options.length > 1 && <p className="caption m-0 -mt-2 text-text-muted">Pick any that fit, or type your own.</p>}
        {q.options.length > 0 && (
          <ul className="m-0 flex list-none flex-col gap-1.5 p-0">
            {q.options.map((o, i) => {
              const on = picked[at].includes(o);
              return (
                <li key={o}>
                  <button type="button" aria-pressed={on} onClick={() => pick(o)}
                          className={cn("flex min-h-11 w-full items-center gap-3 rounded-xl border px-3 text-left text-[14px] text-ink transition-colors disabled:opacity-60 sm:min-h-10",
                                        on ? "border-ink bg-tint-selected" : "border-border-subtle hover:bg-surface-subtle")}>
                    <span className={cn("flex size-6 shrink-0 items-center justify-center rounded-md text-xs font-semibold",
                                        on ? "bg-ink text-surface-card" : "bg-surface-subtle text-text-secondary")}>
                      {on ? <CheckIcon size={13} /> : i + 1}
                    </span>
                    <span className="min-w-0 flex-1 break-words">{o}</span>
                  </button>
                </li>
              );
            })}
          </ul>
        )}
        <label className="flex min-h-11 items-center gap-3 rounded-xl border border-border-subtle px-3 focus-within:border-ink sm:min-h-10">
          <span className="sr-only">Your own answer: {q.ask}</span>
          <input value={typed[at]} placeholder={q.options.length ? "Something else…" : "Your answer"}
                 onChange={(e) => {
                   const value = e.target.value;
                   setTyped((xs) => xs.map((x, j) => (j === at ? value : x)));
                 }}
                 onKeyDown={(e) => {
                   if (e.key === "Enter" && !e.nativeEvent.isComposing) {
                     e.preventDefault();
                     next();
                   }
                 }}
                 className="min-w-0 flex-1 border-0 bg-transparent py-2 text-[14px] text-ink outline-none placeholder:text-text-muted" />
        </label>
      </fieldset>

      <footer className="flex flex-wrap items-center gap-2 border-t border-border-subtle px-4 py-2.5">
        {onSkip && (
          <button type="button" onClick={onSkip} disabled={disabled}
                  className="h-9 rounded-pill px-3 text-[13.5px] font-medium text-text-secondary hover:bg-surface-subtle hover:text-ink disabled:opacity-60">
            Just suggest
          </button>
        )}
        <span className="flex-1" />
        {at > 0 && (
          <button type="button" onClick={() => goTo(at - 1)} disabled={disabled}
                  className="flex h-9 items-center gap-1 rounded-pill px-3 text-[13.5px] font-medium text-ink hover:bg-surface-subtle disabled:opacity-60">
            <ChevronLeftIcon size={15} /> Back
          </button>
        )}
        {last && (
          <button type="button" onClick={send} disabled={disabled || answered === 0}
                  className="h-9 rounded-pill bg-brand-blue px-4 text-[13.5px] font-medium text-white hover:bg-brand-blue-hover disabled:bg-surface-sunk disabled:text-text-muted">
            Send answers
          </button>
        )}
      </footer>
    </section>
  );
}
