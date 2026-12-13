"use client";
// The expert's Twin screen: the global pause switch, the "Pick and confirm"
// training flow, the challenge sheet and the entry to "What it knows".
// Flag off (the training API is a 404) keeps the old switch + placeholder.
import { useCallback, useEffect, useState } from "react";
import { useRouter } from "next/navigation";
import {
  AnswerChoice,
  BotIcon,
  Button,
  Callout,
  ChangeNotice,
  InfoCard,
  LinkIcon,
  MessageCircleIcon,
  NavRow,
  PencilIcon,
  QuestionGrid,
  ScreenTitle,
  Sheet,
  Spinner,
  Switch,
  TextAction,
  ToTeachRow,
  TrashIcon,
  type MenuItem,
} from "@/components/ui";
import { AppShell } from "@/components/app/AppShell";
import { ComingSoonTab } from "@/components/app/ComingSoonTab";
import { AddSourceSheet } from "@/components/app/twin/AddSourceSheet";
import { ChallengeSheet } from "@/components/app/twin/ChallengeSheet";
import { ChangedAnswerSheet } from "@/components/app/twin/ChangedAnswerSheet";
import { CorrectionSheet, type CorrectionRequest } from "@/components/app/twin/CorrectionSheet";
import { ApiError } from "@/lib/api/client";
import { deleteKnowledge, type TestRun } from "@/lib/api/twin";
import { dismissToTeach, getToTeach } from "@/lib/api/calendar";
import { setGlobalTwin } from "@/lib/api/chats";
import { getSession, setSessionTwin, useSession } from "@/lib/chats/session";
import { useExpert } from "@/lib/expert/store";
import { useTwinTraining } from "@/lib/twin/store";
import type { ToTeachResponse } from "@/lib/calendar/types";

export default function Twin() {
  const session = useSession();
  const features = useExpert().expert?.features;
  if (session.status === "ready" && session.isExpert && features?.onboarding_v2) {
    return <ComingSoonTab title="Twin" active="twin" icon={<BotIcon />} />;
  }
  return <TwinScreen />;
}

function TwinScreen() {
  const router = useRouter();
  const session = useSession();
  const training = useTwinTraining(session.status === "ready" && session.isExpert);
  const features = useExpert().expert?.features;
  const calendar = features?.calendar ?? false;
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [challengeOpen, setChallengeOpen] = useState(false);
  const [addSourceOpen, setAddSourceOpen] = useState(false);
  const [answersOpen, setAnswersOpen] = useState(false);
  const [deleteOpen, setDeleteOpen] = useState(false);
  const [deleting, setDeleting] = useState(false);
  const [deleteError, setDeleteError] = useState("");
  const [correction, setCorrection] = useState<CorrectionRequest | null>(null);
  const [drift, setDrift] = useState<TestRun | null>(null);
  const [toTeach, setToTeach] = useState<ToTeachResponse | null>(null);
  const enabled = session.status === "ready" ? (session.me.twin?.enabled ?? true) : true;
  const toTeachEnabled = Boolean(features?.calendar && features?.twin_training);

  const loadToTeach = useCallback(async () => {
    if (!toTeachEnabled) return;
    try {
      const data = await getToTeach();
      setToTeach(data);
      const current = getSession();
      if (current.status === "ready" && current.me.twin) {
        setSessionTwin({ ...current.me.twin, to_teach: data.count });
      }
    } catch {
      setToTeach(null);
    }
  }, [toTeachEnabled]);

  useEffect(() => {
    // The fetch sets state after its await; this is the screen's first load.
    // eslint-disable-next-line react-hooks/set-state-in-effect
    void loadToTeach();
  }, [loadToTeach]);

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
    void loadToTeach();
  };

  const confirmDrift = async () => {
    if (!drift) return;
    if (await training.confirmDrift(drift.id)) {
      setDrift(null);
      void loadToTeach();
    }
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

  async function dismiss(itemId: string) {
    try {
      await dismissToTeach(itemId);
      await loadToTeach();
    } catch {
      setError("We couldn't dismiss that. Try again.");
    }
  }

  async function removeAll() {
    setDeleting(true);
    setDeleteError("");
    try {
      await deleteKnowledge();
      setDeleteOpen(false);
      await training.load();
    } catch (err) {
      setDeleteError(err instanceof ApiError ? err.message : "We couldn't delete it. Try again.");
    } finally {
      setDeleting(false);
    }
  }

  // With the calendar flag the body is only for teaching: the links and the delete move to the ⋮.
  const menuItems: MenuItem[] = calendar
    ? [
        { id: "knows", label: "What it knows", icon: <BotIcon />, onSelect: () => router.push("/twin/knows") },
        { id: "rules", label: "Your rules", icon: <PencilIcon />, onSelect: () => router.push("/twin/rules") },
        ...(features?.sources
          ? [{ id: "source", label: "Add a source", icon: <LinkIcon />, onSelect: () => setAddSourceOpen(true) }]
          : []),
        { id: "answers", label: "When your twin answers", icon: <MessageCircleIcon />, onSelect: () => setAnswersOpen(true) },
        { id: "delete", label: "Delete everything", icon: <TrashIcon />, tone: "danger" as const, onSelect: () => setDeleteOpen(true) },
      ]
    : [];

  return (
    <AppShell title="Twin" active="twin" expertOnly menuItems={menuItems}>
      {calendar ? (
        <button
          type="button"
          aria-haspopup="dialog"
          onClick={() => setAnswersOpen(true)}
          className={`tag inline-flex w-fit items-center gap-1.5 rounded-pill px-3 py-1.5 ${
            enabled ? "bg-tint-blue text-text-chip" : "bg-disabled-fill text-text-secondary"
          }`}
        >
          <BotIcon size={16} /> Your twin answers · {enabled ? "always" : "off"}
        </button>
      ) : (
        <Switch label="AI twin answers in all my chats" checked={enabled} disabled={busy} onChange={(next) => void toggle(next)} />
      )}
      {error && <Callout variant="consent">{error}</Callout>}

      {toTeach && toTeach.items.length > 0 && (
        <section className="flex flex-col gap-2">
          <h2 className="h2 m-0 text-ink">To teach</h2>
          {toTeach.items.map((item) => {
            if (item.kind === "question" && item.question) {
              return (
                <ToTeachRow
                  key={`question-${item.id}`}
                  text={`${item.first_name ?? "Someone"} asked: “${item.question}”. Your twin couldn't answer.`}
                  actionLabel="Teach"
                  onAction={() => setCorrection({
                    question: item.question ?? "",
                    wrongAnswer: item.wrong_answer ?? undefined,
                    origin: "chat_correct",
                    chatMessageId: item.id,
                  })}
                />
              );
            }
            if (item.kind === "source" && item.source_id) {
              return (
                <ToTeachRow
                  key={`source-${item.id}`}
                  text={`${item.source_title ?? "A source"}: ${item.pending_points ?? 0} `
                    + `${item.pending_points === 1 ? "thing" : "things"} Wi learned, to check.`}
                  actionLabel="Review"
                  onAction={() => router.push(`/twin/source?s=${item.source_id}`)}
                />
              );
            }
            if (item.kind === "changed" && item.test_run_id && item.example_id && item.question
              && item.approved_answer && item.answer && item.ran_at) {
              return (
                <ToTeachRow
                  key={`changed-${item.id}`}
                  text={`Changed answer: “${item.question}”.`}
                  actionLabel="Check"
                  onAction={() => setDrift({
                    id: item.test_run_id ?? "",
                    example_id: item.example_id ?? "",
                    question: item.question ?? "",
                    approved_answer: item.approved_answer ?? "",
                    answer: item.answer ?? "",
                    ran_at: item.ran_at ?? "",
                  })}
                />
              );
            }
            return null;
          })}
        </section>
      )}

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

          {!calendar && training.drifts.map((run) => (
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

          {!calendar && (
            <>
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
      {answersOpen && (
        <Sheet open onClose={() => setAnswersOpen(false)} title="When your twin answers">
          <div className="flex flex-col gap-4">
            <Switch
              label="Your twin answers in all your chats"
              checked={enabled}
              disabled={busy}
              onChange={(next) => void toggle(next)}
            />
            <Button variant="secondary" onClick={() => setAnswersOpen(false)}>
              Done
            </Button>
          </div>
        </Sheet>
      )}
      {deleteOpen && (
        <Sheet open onClose={() => setDeleteOpen(false)} title="Delete everything your twin knows?">
          <div className="flex flex-col gap-4">
            <p className="body m-0 text-text-secondary">
              This deletes every source, learned point, rule and example. Your profile stays. This can&apos;t be undone.
            </p>
            {deleteError && <Callout variant="consent">{deleteError}</Callout>}
            <Button variant="secondary" onClick={() => setDeleteOpen(false)} disabled={deleting}>
              Cancel
            </Button>
            <Button onClick={() => void removeAll()} busy={deleting}>Delete everything</Button>
          </div>
        </Sheet>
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
        <CorrectionSheet
          request={correction}
          onClose={() => setCorrection(null)}
          onSaved={saved}
          onDismiss={correction.origin === "chat_correct" && correction.chatMessageId
            ? () => {
                const messageId = correction.chatMessageId;
                setCorrection(null);
                if (messageId) void dismiss(messageId);
              }
            : undefined}
        />
      )}
    </AppShell>
  );
}
