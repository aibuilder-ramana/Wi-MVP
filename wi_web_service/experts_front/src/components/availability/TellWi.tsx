"use client";
// "Tell Wi": one sentence in, a proposed change out. The caller decides what
// applying it means; nothing is saved by asking.
import { useState } from "react";
import { PromptChips, Spinner } from "@/components/ui";
import { ApiError } from "@/lib/api/client";
import { interpret, type Proposal, type Settings } from "@/lib/availability/api";

export function TellWi({ settings, placeholder, chips, onProposal }: {
  settings: Settings;
  placeholder: string;
  chips: string[];
  onProposal: (proposal: Proposal, said: string) => void;
}) {
  const [text, setText] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  async function send(sentence: string) {
    const said = sentence.trim();
    if (!said || busy) return;
    setText(said);
    setBusy(true);
    setError("");
    try {
      const proposal = await interpret(said, settings);
      setText("");
      onProposal(proposal, said);
    } catch (failure) {
      setError(failure instanceof ApiError && failure.code === "ai_unavailable"
        ? "Wi can't read that right now. Set it below instead."
        : "Something went wrong. Please try again.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="flex flex-col gap-3">
      <form
        className="flex items-center gap-2 rounded-2xl border border-border-control bg-surface-card py-1.5 pr-1.5 pl-4"
        onSubmit={(event) => { event.preventDefault(); void send(text); }}
      >
        <input
          aria-label="Tell Wi when you take calls"
          value={text}
          maxLength={400}
          onChange={(event) => setText(event.target.value)}
          placeholder={placeholder}
          className="h-9 min-w-0 flex-1 border-0 bg-transparent text-[15px] text-ink outline-none"
        />
        <button type="submit" disabled={busy || !text.trim()} aria-label="Send"
                className="flex size-9 shrink-0 items-center justify-center rounded-full bg-brand-blue text-white disabled:bg-disabled-fill disabled:text-disabled-ink">
          {busy ? <Spinner size={16} /> : <span aria-hidden="true">↑</span>}
        </button>
      </form>
      <PromptChips prompts={chips} onPick={(prompt) => void send(prompt)} disabled={busy} label="Examples" />
      {error && <p role="alert" className="caption m-0 text-warning-ink">{error}</p>}
    </div>
  );
}
