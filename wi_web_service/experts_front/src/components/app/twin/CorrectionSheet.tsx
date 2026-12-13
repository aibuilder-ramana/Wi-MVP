"use client";
// The correction flow shared by a picked answer and the challenge: the right
// answer (text or voice), the why, then the general rule Wi proposes and the
// sources that seem to disagree. The example is saved by the server before it
// asks the model; if this request fails, the fields stay and Try again retries.
import { useState } from "react";
import { Callout, Button, ProposedRule, Sheet, TextAction, TextArea, VoiceInput } from "@/components/ui";
import { ApiError } from "@/lib/api/client";
import { transcribe } from "@/lib/api/expert";
import * as api from "@/lib/api/twin";
import { newClientId } from "./ids";

export interface CorrectionRequest {
  question: string;
  wrongAnswer?: string;
  origin: api.CorrectionOrigin;
  questionId?: string;
  chatMessageId?: string;
  /** A drifted fixed-test card: the correction updates that question's answer. */
  testRunId?: string;
}

function errorText(error: unknown): string {
  if (error instanceof ApiError) return error.message;
  return "That didn't work. Try again.";
}

export function CorrectionSheet({
  request,
  onClose,
  onSaved,
  onDismiss,
}: {
  request: CorrectionRequest;
  onClose: () => void;
  onSaved: () => void;
  /** "Dismiss" for a question from "To teach": it leaves the list without a correction. */
  onDismiss?: () => void;
}) {
  const [rightAnswer, setRightAnswer] = useState("");
  const [why, setWhy] = useState("");
  const [clientId] = useState(newClientId);
  const [busy, setBusy] = useState(false);
  const [voiceBusy, setVoiceBusy] = useState(false);
  const [error, setError] = useState("");
  const [result, setResult] = useState<api.CorrectOut | null>(null);
  const [editing, setEditing] = useState(false);
  const [ruleDraft, setRuleDraft] = useState("");
  const [ruleBusy, setRuleBusy] = useState(false);

  const submit = async () => {
    if (!rightAnswer.trim() || busy || voiceBusy) return;
    setBusy(true);
    setError("");
    try {
      const out = await api.correct({
        question: request.question,
        wrong_answer: request.wrongAnswer,
        right_answer: rightAnswer.trim(),
        why: why.trim() || undefined,
        origin: request.origin,
        client_id: clientId,
        question_id: request.questionId,
        chat_message_id: request.chatMessageId,
        test_run_id: request.testRunId,
      });
      setResult(out);
      setRuleDraft(out.proposed_rule ?? "");
    } catch (err) {
      setError(errorText(err));
    } finally {
      setBusy(false);
    }
  };

  const saveRule = async (text: string) => {
    if (!result || !text.trim()) return;
    setRuleBusy(true);
    setError("");
    try {
      await api.createRule(text.trim(), result.example_id);
      onSaved();
    } catch (err) {
      setError(errorText(err));
      setRuleBusy(false);
    }
  };

  return (
    <Sheet open onClose={onClose} title="Tell your twin the right answer">
      {!result ? (
        <div className="flex flex-col gap-4">
          {request.wrongAnswer && (
            <Callout variant="consent">
              <p className="m-0">The answer it gave was:</p>
              <p className="m-0">{request.wrongAnswer}</p>
            </Callout>
          )}
          <TextArea
            label="The right answer"
            value={rightAnswer}
            onChange={(event) => setRightAnswer(event.target.value)}
            rows={4}
            disabled={busy || voiceBusy}
            placeholder="What would you tell the client?"
          />
          <VoiceInput
            label="Or say it"
            transcribe={(audio) => transcribe(audio).then((out) => out.text)}
            onText={(text) => setRightAnswer((current) => (current ? `${current} ${text}` : text))}
            onBusyChange={setVoiceBusy}
          />
          <TextArea
            label="Why? (optional)"
            value={why}
            onChange={(event) => setWhy(event.target.value)}
            rows={3}
            disabled={busy || voiceBusy}
            placeholder="The reason helps your twin generalize."
          />
          {error && <Callout variant="consent">{error}</Callout>}
          <Button onClick={() => void submit()} busy={busy} disabled={!rightAnswer.trim() || voiceBusy}>
            Save my correction
          </Button>
          {onDismiss && (
            <TextAction onClick={onDismiss} disabled={busy || voiceBusy}>
              Dismiss
            </TextAction>
          )}
        </div>
      ) : (
        <div className="flex flex-col gap-4">
          <Callout variant="info">Your correction is saved.</Callout>
          {result.conflicts.length > 0 && (
            <div className="flex flex-col gap-2 rounded-xl border border-border-info bg-tint-blue-soft p-4">
              <p className="label m-0 text-ink-strong-blue">Your sources say something different</p>
              {result.conflicts.map((conflict) => (
                <p key={`${conflict.source_id}-${conflict.snippet}`} className="caption m-0 text-ink-strong-blue">
                  <strong>{conflict.title ?? "A source"}:</strong> {conflict.snippet}
                </p>
              ))}
              <p className="caption m-0 text-ink-strong-blue">
                Your correction is saved and will be used; check the source if you want to change it.
              </p>
            </div>
          )}
          {editing ? (
            <div className="flex flex-col gap-3">
              <TextArea
                label="Your rule"
                value={ruleDraft}
                onChange={(event) => setRuleDraft(event.target.value)}
                rows={3}
                maxLength={300}
              />
              <Button onClick={() => void saveRule(ruleDraft)} busy={ruleBusy} disabled={!ruleDraft.trim()}>
                Save rule
              </Button>
              <TextAction onClick={() => setEditing(false)} disabled={ruleBusy}>Cancel</TextAction>
            </div>
          ) : result.proposed_rule ? (
            <ProposedRule
              rule={result.proposed_rule}
              onYes={() => void saveRule(result.proposed_rule ?? "")}
              onEdit={() => setEditing(true)}
              onOnlyThis={onSaved}
              busy={ruleBusy}
            />
          ) : (
            <div className="flex flex-col gap-3">
              <Callout variant="consent">
                We saved your correction, but couldn&apos;t propose a general rule this time.
              </Callout>
              <Button onClick={onSaved}>Done</Button>
            </div>
          )}
          {error && <Callout variant="consent">{error}</Callout>}
        </div>
      )}
    </Sheet>
  );
}
