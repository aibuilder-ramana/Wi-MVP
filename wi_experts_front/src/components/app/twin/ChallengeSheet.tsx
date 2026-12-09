"use client";
// "Challenge your twin": the expert writes or says a question, the twin answers
// once with its grounding, and the expert approves it (with stars) or sends it
// to the correction sheet. The question and the answer stay on screen if the
// request fails; the fields are never cleared for the expert.
import { useState } from "react";
import {
  Button,
  Callout,
  GroundingNote,
  PromptChips,
  Sheet,
  Spinner,
  StarIcon,
  TextArea,
  VoiceInput,
} from "@/components/ui";
import { ApiError } from "@/lib/api/client";
import { transcribe } from "@/lib/api/expert";
import * as api from "@/lib/api/twin";
import { newClientId } from "./ids";

const PROMPTS = [
  "What does a beginner always get wrong?",
  "Where do you disagree with what people read online?",
  "What do you tell clients that nobody else tells them?",
  "A question you'd love a client to ask",
];

function errorText(error: unknown): string {
  if (error instanceof ApiError) return error.message;
  return "That didn't work. Try again.";
}

export function ChallengeSheet({
  onClose,
  onNeedsCorrection,
  onSaved,
}: {
  onClose: () => void;
  onNeedsCorrection: (question: string, wrongAnswer: string) => void;
  onSaved?: () => void;
}) {
  const [question, setQuestion] = useState("");
  const [clientId, setClientId] = useState(newClientId);
  const [answer, setAnswer] = useState<api.ChallengeOut | null>(null);
  const [busy, setBusy] = useState(false);
  const [voiceBusy, setVoiceBusy] = useState(false);
  const [error, setError] = useState("");
  const [askingStars, setAskingStars] = useState(false);
  const [saved, setSaved] = useState(false);

  const ask = async () => {
    if (!question.trim() || busy || voiceBusy) return;
    const id = newClientId();
    setClientId(id);
    setBusy(true);
    setError("");
    setAnswer(null);
    setAskingStars(false);
    setSaved(false);
    try {
      setAnswer(await api.challengeTwin(question.trim(), id));
    } catch (err) {
      setError(errorText(err));
    } finally {
      setBusy(false);
    }
  };

  const saveStars = async (stars: number) => {
    if (!answer || busy) return;
    setBusy(true);
    setError("");
    try {
      const out = await api.verdict(answer.challenge_id, clientId, true, stars);
      if (out.needs_correction) {
        onNeedsCorrection(question.trim(), answer.text);
        onClose();
        return;
      }
      setSaved(true);
      onSaved?.();
    } catch (err) {
      setError(errorText(err));
    } finally {
      setBusy(false);
    }
  };

  return (
    <Sheet open onClose={onClose} title="Challenge your twin">
      <div className="flex flex-col gap-4">
        {!answer && (
          <>
            {!question.trim() && (
              <PromptChips prompts={PROMPTS} onPick={setQuestion} disabled={busy || voiceBusy} />
            )}
            <TextArea
              label="Your question"
              value={question}
              onChange={(event) => setQuestion(event.target.value)}
              rows={4}
              disabled={busy || voiceBusy}
              placeholder="Ask it something a client would ask you."
            />
            <VoiceInput
              label="Or say it"
              transcribe={(audio) => transcribe(audio).then((out) => out.text)}
              onText={(text) => setQuestion((current) => (current ? `${current} ${text}` : text))}
              onBusyChange={setVoiceBusy}
            />
            {error && <Callout variant="consent">{error}</Callout>}
            <Button onClick={() => void ask()} busy={busy} disabled={!question.trim() || voiceBusy}>
              Ask my twin
            </Button>
          </>
        )}

        {busy && !answer && (
          <p aria-live="polite" className="caption m-0 flex items-center gap-2 text-text-secondary">
            <Spinner size={16} className="text-brand-blue" /> Your twin is thinking…
          </p>
        )}

        {answer && (
          <div className="flex flex-col gap-2.5 rounded-xl border border-border-info bg-tint-blue-soft p-4">
            <GroundingNote grounding={answer.grounding} />
            <p className="body m-0 whitespace-pre-wrap text-ink">{answer.text}</p>
          </div>
        )}

        {answer && !saved && !askingStars && (
          <div className="flex flex-col gap-2">
            <p className="label m-0 text-ink">Is this right?</p>
            <Button onClick={() => setAskingStars(true)} disabled={busy}>
              Yes, this is right
            </Button>
            <Button
              variant="secondary"
              onClick={() => {
                onNeedsCorrection(question.trim(), answer.text);
                onClose();
              }}
              disabled={busy}
            >
              No, let me correct it
            </Button>
          </div>
        )}

        {answer && askingStars && !saved && (
          <div className="flex flex-col gap-2">
            <p className="label m-0 text-ink">How would you rate this answer?</p>
            <div className="flex items-center justify-between gap-1">
              {[1, 2, 3, 4, 5].map((stars) => (
                <button
                  key={stars}
                  type="button"
                  aria-label={`${stars} stars`}
                  onClick={() => void saveStars(stars)}
                  disabled={busy}
                  className="inline-flex min-h-touch min-w-touch items-center justify-center rounded-full text-brand-blue hover:bg-tint-blue disabled:cursor-not-allowed disabled:text-disabled-ink"
                >
                  <StarIcon size={24} fill="currentColor" />
                </button>
              ))}
            </div>
            {error && <Callout variant="consent">{error}</Callout>}
          </div>
        )}

        {saved && (
          <div className="flex flex-col gap-3">
            <Callout variant="info">Saved. Your twin will use this.</Callout>
            <Button variant="secondary" onClick={onClose}>Close</Button>
          </div>
        )}

        {answer && error && !askingStars && !saved && <Callout variant="consent">{error}</Callout>}
      </div>
    </Sheet>
  );
}
