"use client";
// The optional twin round at the end of onboarding (X10): one "Pick and
// confirm", with the same pieces as the Twin tab. It is only part of the flow
// with EXPERT_TWIN_TRAINING_ENABLED and can be skipped ("Later").
import { useRouter } from "next/navigation";
import { useState, type ReactNode } from "react";
import {
  AnswerChoice,
  Button,
  Callout,
  CheckIcon,
  QuestionGrid,
  Screen,
  ScreenHeader,
  ScreenTitle,
  Spinner,
  TextAction,
} from "@/components/ui";
import { CorrectionSheet, type CorrectionRequest } from "@/components/app/twin/CorrectionSheet";
import { useStepGuard } from "@/lib/expert/use-guard";
import { progressFor } from "@/lib/onboarding/steps";
import { useTwinTraining } from "@/lib/twin/store";

export default function TwinRound() {
  const state = useStepGuard("twin");
  const router = useRouter();
  const enabled = state.status === "ready" && Boolean(state.expert?.features?.twin_training);
  const training = useTwinTraining(enabled);
  const progress = progressFor("twin", state.expert?.features);
  const [finished, setFinished] = useState(false);
  const [correction, setCorrection] = useState<CorrectionRequest | null>(null);

  const ready = () => router.replace("/onboarding/ready");

  if (state.status === "loading" || !state.expert || !enabled) {
    return (
      <Screen header={<ScreenHeader label="Join Wi as an expert" progress={progress} />}>
        <div className="flex flex-1 items-center justify-center">
          <Spinner size={24} className="text-brand-blue" />
        </div>
      </Screen>
    );
  }

  if (finished) {
    return (
      <Screen
        header={<ScreenHeader label="Join Wi as an expert" progress={progress} />}
        footer={<Button onClick={ready}>Continue</Button>}
      >
        <div className="mt-4 flex flex-col items-start gap-4">
          <span className="inline-flex size-14 items-center justify-center rounded-full bg-success text-white animate-[wiShow_0.45s_ease-out]">
            <CheckIcon size={30} strokeWidth={2.5} />
          </span>
          <ScreenTitle
            title="Your twin learned something from you."
            intro="It will use it when it answers as you. You can teach it more from the Twin tab whenever you want."
          />
        </div>
      </Screen>
    );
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

  const chooseBest = async (answerId: string) => {
    if (await training.chooseBest(answerId)) setFinished(true);
  };

  let main: ReactNode = null;
  if (training.status === "ready" && training.selected && training.answersStatus === "ready") {
    if (training.allMarked && !training.allCorrect) {
      main = (
        <Button onClick={() => void check()} busy={training.busy}>
          Check answers
        </Button>
      );
    } else if (!training.allMarked) {
      main = <p className="caption m-0 text-center text-text-muted">Mark every answer to continue.</p>;
    } else if (training.allCorrect) {
      main = <p className="caption m-0 text-center text-brand-blue">Choose the answer that sounds like you.</p>;
    }
  }

  return (
    <Screen
      header={<ScreenHeader label="Join Wi as an expert" progress={progress} />}
      footer={
        <>
          {main}
          <Button variant="link" onClick={ready} disabled={training.busy}>
            Later
          </Button>
        </>
      }
    >
      <ScreenTitle
        title="Meet your twin"
        intro="Teach it one thing. Your twin answers as you, and what you teach it now is what it uses from day one."
      />

      {training.status === "off" ? (
        <Callout variant="consent">The twin round isn&apos;t available right now. You can teach it later from the Twin tab.</Callout>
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
          {training.notice && <Callout variant="info">{training.notice}</Callout>}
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
              <h2 className="h3 m-0 text-ink">{training.selected.text}</h2>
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
                  <Button variant="secondary" onClick={() => void training.pickQuestion(training.selected!)}>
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
                        onBest={training.allCorrect ? () => void chooseBest(answer.id) : undefined}
                        disabled={training.busy}
                      />
                    );
                  })}
                  {training.error && <Callout variant="consent">{training.error}</Callout>}
                  <TextAction onClick={() => void training.load()}>Pick another question</TextAction>
                </>
              )}
            </div>
          )}
        </>
      )}

      {correction && (
        <CorrectionSheet
          request={correction}
          onClose={() => setCorrection(null)}
          onSaved={() => {
            setCorrection(null);
            setFinished(true);
          }}
        />
      )}
    </Screen>
  );
}
