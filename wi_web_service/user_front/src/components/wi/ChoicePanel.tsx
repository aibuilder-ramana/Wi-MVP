"use client";
// "Is this about one of these, or something new?" - when Wi isn't sure what a
// message answers (super-root agent/reply/handle.py _ask_which, _ask_check),
// asked just above the message box like Wi's clarifying questions (owner,
// 2026-12-29), not as buttons under the message. Each choice is one of the
// message's own buttons, so a pick goes back exactly as a tap did.
import { useState } from "react";
import { ChevronDownIcon, CloseIcon, cn } from "@/components/ui";
import type { WiButton } from "@/lib/api/wi";

/** The [Something new] button (store.py NEW_THING_ANSWER = "w"). */
const isNewThing = (b: WiButton) => /^oi:[^:]+:w$/.test(b.id);
/** A pick (PICK_CODES pa..pi) or [For the email] (FOR_THAT_ANSWER = "a"). */
const isPick = (b: WiButton) => /^oi:[^:]+:(p[a-i]|a)$/.test(b.id);

export type Choice = { button: WiButton; title: string; detail: string };
export type Choosing = { heading: string; said: string; choices: Choice[]; newThing: WiButton };

/** The message as a choice to make, or null when it isn't one. */
export function parseChoice(text: string, buttons: WiButton[] | undefined): Choosing | null {
  const newThing = buttons?.find(isNewThing);
  const picks = buttons?.filter(isPick) ?? [];
  if (!newThing || !picks.length) return null;
  const [head = "", ...rest] = text.split("\n");
  const said = head.match(/"(.*)"/)?.[1] ?? "";
  const body = rest.map((l) => l.trim()).filter(Boolean);
  const numbered = body.filter((l) => /^\d+\.\s/.test(l)).map((l) => l.replace(/^\d+\.\s*/, ""));
  const which = head.includes("about one of these") || head.startsWith("Which one");
  const choices = picks.map((b, i) => ({
    button: b,
    title: b.title,
    // A pick: its line in the message (titles alone can repeat: "Your email", "Your email").
    // [For the email]: the question it answers.
    detail: (which ? numbered[i] : body.join(" ")) ?? "",
  }));
  return {
    heading: which ? "Is this about one of these, or something new?" : "Is this your answer to Wi's question, or something new?",
    said, choices, newThing,
  };
}

/** In the chat: one short line where the message was. */
export function ChoiceLine({ choosing, waiting }: { choosing: Choosing; waiting: boolean }) {
  const [open, setOpen] = useState(false);
  return (
    <div className="flex max-w-[560px] flex-col gap-2">
      <button type="button" onClick={() => setOpen((o) => !o)} aria-expanded={open}
              className="flex items-center gap-1.5 self-start rounded-md text-left text-[15px] leading-6 text-ink hover:text-text-secondary">
        {waiting ? "Wi wants to check what this is about — answer below." : "Wi checked what this was about."}
        <ChevronDownIcon size={15} className={cn("shrink-0 text-text-muted transition-transform", open && "rotate-180")} />
      </button>
      {open && (
        <ul className="m-0 flex flex-col gap-1 pl-5 text-[14px] leading-[21px] text-text-secondary">
          {choosing.choices.map((c) => <li key={c.button.id}>{c.detail || c.title}</li>)}
          <li>Something new</li>
        </ul>
      )}
    </div>
  );
}

/** Above the message box: the choices, one tap each. */
export function ChoicePanel({ choosing, disabled, onPick }: {
  choosing: Choosing; disabled: boolean; onPick: (button: WiButton) => void;
}) {
  const [hidden, setHidden] = useState(false);
  if (hidden) {
    return (
      <button type="button" onClick={() => setHidden(false)}
              className="mb-2 flex h-9 items-center gap-2 self-start rounded-pill border border-border-control bg-surface-card px-3.5 text-[13px] font-medium text-ink shadow-card hover:bg-surface-subtle">
        Answer Wi&apos;s question
      </button>
    );
  }
  const rows = [...choosing.choices, { button: choosing.newThing, title: "Something new", detail: "Wi treats your message as a new request." }];
  return (
    <section aria-label="Wi's question"
             className="mb-2 flex max-h-[min(60dvh,460px)] flex-col overflow-hidden rounded-[18px] border border-border-control bg-surface-card shadow-card">
      <header className="flex items-start gap-2 border-b border-border-subtle px-4 py-2.5">
        <div className="flex min-w-0 flex-1 flex-col gap-0.5">
          <h2 className="m-0 text-[15px] font-medium leading-[22px] text-ink">{choosing.heading}</h2>
          {choosing.said && <p className="caption m-0 truncate text-text-muted">You said: “{choosing.said}”</p>}
        </div>
        <button type="button" aria-label="Hide the question" title="Hide" onClick={() => setHidden(true)}
                className="flex size-7 shrink-0 items-center justify-center rounded-md text-text-muted hover:bg-surface-subtle hover:text-ink">
          <CloseIcon size={15} />
        </button>
      </header>
      <ul className="m-0 flex min-h-0 list-none flex-col gap-1.5 overflow-y-auto p-0 px-4 py-3">
        {rows.map((c, i) => (
          <li key={c.button.id}>
            <button type="button" disabled={disabled} onClick={() => onPick(c.button)}
                    className="flex min-h-11 w-full items-center gap-3 rounded-xl border border-border-subtle px-3 py-2 text-left text-ink transition-colors hover:bg-surface-subtle disabled:opacity-60">
              <span className="flex size-6 shrink-0 items-center justify-center rounded-md bg-surface-subtle text-xs font-semibold text-text-secondary">
                {i + 1}
              </span>
              <span className="flex min-w-0 flex-1 flex-col">
                <span className="text-[14px] font-medium">{c.title}</span>
                {c.detail && <span className="line-clamp-2 text-[13px] leading-[18px] text-text-secondary">{c.detail}</span>}
              </span>
            </button>
          </li>
        ))}
      </ul>
    </section>
  );
}
