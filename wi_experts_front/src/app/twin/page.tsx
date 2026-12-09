"use client";
// The expert's Twin screen: the global pause switch, the "Pick and confirm"
// training flow, the challenge sheet and the entry to "What it knows".
// Flag off (the training API is a 404) keeps the old switch + placeholder.
import { useState } from "react";
import { useRouter } from "next/navigation";
import {
  AnswerChoice,
  BotIcon,
  Button,
  Callout,
  ChangeNotice,
  InfoCard,
  LinkIcon,
  NavRow,
  PencilIcon,
  QuestionGrid,
  ScreenTitle,
  Spinner,
  Switch,
  TextAction,
} from "@/components/ui";
import { AppShell } from "@/components/app/AppShell";
import { AddSourceSheet } from "@/components/app/twin/AddSourceSheet";
import { ChallengeSheet } from "@/components/app/twin/ChallengeSheet";
import { ChangedAnswerSheet } from "@/components/app/twin/ChangedAnswerSheet";
import { CorrectionSheet, type CorrectionRequest } from "@/components/app/twin/CorrectionSheet";
import { ApiError } from "@/lib/api/client";
import type { TestRun } from "@/lib/api/twin";
import { setGlobalTwin } from "@/lib/api/chats";
import { setSessionTwin, useSession } from "@/lib/chats/session";
import { useTwinTraining } from "@/lib/twin/store";

export default function Twin() {
  const router = useRouter();
  const session = useSession();
  const training = useTwinTraining(session.status === "ready" && session.isExpert);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [challengeOpen, setChallengeOpen] = useState(false);
  const [addSourceOpen, setAddSourceOpen] = useState(false);
  const [correction, setCorrection] = useState<CorrectionRequest | null>(null);
  const [drift, setDrift] = useState<TestRun | null>(null);
  const enabled = session.status === "ready" ? (session.me.twin?.enabled ?? true) : true;

  async function toggle(next: boolean) {
    setBusy(true);
    setError("");
    try {
      const result = await setGlobalTwin(next);
      setSessionTwin(result.twin);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "We couldn't change that. Try again.");
    } finally {
      setBusy(false);
    }
  }

  const check = async () => {
    const result = await training.checkAnswers();
    if (result) {
      setCorrection({
        question: result.question.text,
        wrongAnswer: result.wrongAnswer,
        origin: "train_pick",
        questionId: result.question.id,
      });
    }
  };

  const saved = () => {
    setCorrection(null);
    void training.load();
  };

  const confirmDrift = async () => {
    if (!drift) return;
    if (await training.confirmDrift(drift.id)) setDrift(null);
  };

  const correctDrift = () => {
    if (!drift) return;
    setCorrection({
      question: drift.question,
      wrongAnswer: drift.answer,
      origin: "train_challenge",
      testRunId: drift.id,
    });
    setDrift(null);
  };

  return (
    <AppShell title="Twin" active="twin" expertOnly>
      <Switch label="AI twin answers in all my chats" checked={enabled} disabled={busy} onChange={(next) => void toggle(next)} />
      {error && <Callout variant="consent">{error}</Callout>}

      {training.status === "off" || training.status === "idle" ? (
        <InfoCard icon={<BotIcon />}>
          Soon you&apos;ll train and set up your AI twin here: what it knows, how it talks, and what it should never answer.
        </InfoCard>
      ) : training.status === "loading" ? (
        <div className="flex flex-1 items-center justify-center py-10">
          <Spinner size={24} className="text-brand-blue" />
        </div>
      ) : training.status === "error" ? (
        <div className="flex flex-col gap-3">
          <Callout variant="consent">{training.error}</Callout>
          <Button variant="secondary" onClick={() => void training.load()}>Try again</Button>
        </div>
      ) : (
        <>
          <ScreenTitle title="Your twin" intro="Your twin answers as you. Teach it what only you know." />
          {training.count > 0 && (
            <p className="body m-0 text-text-secondary">
              Your twin has learned <strong className="text-ink">{training.count}</strong>{" "}
              {training.count === 1 ? "thing" : "things"} from you.
            </p>
          )}
          {training.notice && <Callout variant="info">{training.notice}</Callout>}

          {training.drifts.map((run) => (
            <ChangeNotice
              key={run.id}
              title="Your twin now answers something differently"
              action="Check it"
              onAction={() => setDrift(run)}
              disabled={training.busy}
            >
              {run.question}
            </ChangeNotice>
          ))}

          <section className="flex flex-col gap-3">
            <h2 className="h2 m-0 text-ink">Pick and confirm</h2>
            {!training.selected ? (
              <>
                <p className="body m-0 text-text-secondary">
                  Pick one of the four questions your twin would like to be better at.
                </p>
                <QuestionGrid
                  questions={training.questions}
                  onPick={(id) => {
                    const question = training.questions.find((item) => item.id === id);
                    if (question) void training.pickQuestion(question);
                  }}
                  disabled={training.answersStatus === "loading"}
                />
              </>
            ) : (
              <div className="flex flex-col gap-3">
                <div className="flex items-start justify-between gap-3">
                  <h3 className="h3 m-0 text-ink">{training.selected.text}</h3>
                  <TextAction onClick={() => void training.load()}>Change</TextAction>
                </div>
                <p className="body m-0 text-text-secondary">
                  Mark every answer correct or incorrect. Then choose the one that sounds like you.
                </p>
                {training.answersStatus === "loading" && (
                  <p className="caption m-0 flex items-center gap-2 text-text-secondary">
                    <Spinner size={16} className="text-brand-blue" /> Your twin is writing two or three answers…
                  </p>
                )}
                {training.answersStatus === "error" && (
                  <div className="flex flex-col gap-2">
                    <Callout variant="consent">{training.error}</Callout>
                    <Button
                      variant="secondary"
                      onClick={() => {
                        if (training.selected) void training.pickQuestion(training.selected);
                      }}
                    >
                      Try again
                    </Button>
                  </div>
                )}
                {training.answersStatus === "ready" && (
                  <>
                    {training.answers.map((answer) => {
                      const state = training.best === answer.id
                        ? "best"
                        : training.marked[answer.id] === "correct"
                          ? "correct"
                          : training.marked[answer.id] === "incorrect"
                            ? "incorrect"
                            : "default";
                      return (
                        <AnswerChoice
                          key={answer.id}
                          text={answer.text}
                          grounding={answer.grounding}
                          state={state}
                          onCorrect={() => training.markAnswer(answer.id, "correct")}
                          onIncorrect={() => training.markAnswer(answer.id, "incorrect")}
                          onBest={training.allCorrect ? () => void training.chooseBest(answer.id) : undefined}
                          disabled={training.busy}
                        />
                      );
                    })}
                    {training.allCorrect ? (
                      <p className="caption m-0 text-brand-blue">Choose the answer that sounds like you.</p>
                    ) : training.allMarked ? (
                      <Button onClick={() => void check()} busy={training.busy}>
                        Check answers
                      </Button>
                    ) : (
                      <p className="caption m-0 text-text-muted">Mark every answer to continue.</p>
                    )}
                    {training.answersStatus === "ready" && training.error && (
                      <Callout variant="consent">{training.error}</Callout>
                    )}
                  </>
                )}
              </div>
            )}
          </section>

          <Button variant="secondary" onClick={() => setChallengeOpen(true)}>
            Challenge your twin
          </Button>

          <NavRow
            href="/twin/knows"
            icon={<BotIcon />}
            title="What it knows"
            detail="Your teaching, sources and profile"
          />
          <NavRow
            href="/twin/rules"
            icon={<PencilIcon />}
            title="Your rules"
            detail="In your words, in every chat"
          />
          <Button variant="secondary" icon={<LinkIcon />} onClick={() => setAddSourceOpen(true)}>
            Add a source
          </Button>
        </>
      )}

      {addSourceOpen && (
        <AddSourceSheet
          onClose={() => setAddSourceOpen(false)}
          onAdded={(source) => {
            setAddSourceOpen(false);
            router.push(`/twin/source?s=${source.id}`);
          }}
        />
      )}
      {challengeOpen && (
        <ChallengeSheet
          onClose={() => setChallengeOpen(false)}
          onNeedsCorrection={(question, wrongAnswer) => setCorrection({
            question, wrongAnswer, origin: "train_challenge",
          })}
        />
      )}
      {drift && (
        <ChangedAnswerSheet
          run={drift}
          onClose={() => setDrift(null)}
          onConfirm={() => void confirmDrift()}
          onCorrect={correctDrift}
          busy={training.busy}
          error={training.error}
        />
      )}
      {correction && (
        <CorrectionSheet request={correction} onClose={() => setCorrection(null)} onSaved={saved} />
      )}
    </AppShell>
  );
}
