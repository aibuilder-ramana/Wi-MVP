"use client";
// The state of the main Twin training flow: the four questions, the answers,
// the marks and the chosen answer. The pages read it through this hook; the
// correction and challenge sheets call the API directly.
import { useCallback, useEffect, useState } from "react";
import { ApiError } from "@/lib/api/client";
import * as api from "@/lib/api/twin";

export type TrainingStatus = "idle" | "loading" | "off" | "ready" | "error";
export type AnswersStatus = "idle" | "loading" | "ready" | "error";
export type Mark = "correct" | "incorrect";

function errorText(error: unknown): string {
  if (error instanceof ApiError) return error.message;
  return "That didn't work. Try again.";
}

export function useTwinTraining(enabled: boolean) {
  const [status, setStatus] = useState<TrainingStatus>("loading");
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [questions, setQuestions] = useState<api.TrainingQuestion[]>([]);
  const [count, setCount] = useState(0);
  const [drifts, setDrifts] = useState<api.TestRun[]>([]);
  const [selected, setSelected] = useState<api.TrainingQuestion | null>(null);
  const [answers, setAnswers] = useState<api.TrainingAnswer[]>([]);
  const [answersStatus, setAnswersStatus] = useState<AnswersStatus>("idle");
  const [marked, setMarked] = useState<Record<string, Mark>>({});
  const [best, setBest] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const load = useCallback(async () => {
    if (!enabled) {
      setStatus("idle");
      return;
    }
    setStatus("loading");
    setError("");
    setNotice("");
    setSelected(null);
    setAnswers([]);
    setAnswersStatus("idle");
    setMarked({});
    setBest(null);
    try {
      const [training, changed] = await Promise.all([api.getTrainingQuestions(), api.getTestRuns()]);
      setQuestions(training.questions);
      setCount(training.count);
      setDrifts(changed);
      setStatus("ready");
    } catch (err) {
      if (err instanceof ApiError && err.status === 404) {
        setStatus("off");
        return;
      }
      setStatus("error");
      setError(errorText(err));
    }
  }, [enabled]);

  useEffect(() => {
    // Initial fetch: the state changes happen inside the async load, not in this render.
    // eslint-disable-next-line react-hooks/set-state-in-effect
    void load();
  }, [load]);

  const pickQuestion = useCallback(async (question: api.TrainingQuestion) => {
    setSelected(question);
    setAnswers([]);
    setAnswersStatus("loading");
    setMarked({});
    setBest(null);
    setError("");
    try {
      setAnswers(await api.getTrainingAnswers(question.id));
      setAnswersStatus("ready");
    } catch (err) {
      setAnswersStatus("error");
      setError(errorText(err));
    }
  }, []);

  const markAnswer = useCallback((answerId: string, mark: Mark) => {
    setBest(null);
    setMarked((current) => ({ ...current, [answerId]: mark }));
  }, []);

  const correctIds = answers.filter((answer) => marked[answer.id] === "correct").map((answer) => answer.id);
  const allMarked = answers.length > 0 && answers.every((answer) => marked[answer.id] !== undefined);
  const allCorrect = allMarked && answers.every((answer) => marked[answer.id] === "correct");

  /** After marking: if every answer is right, the screen shows "This one sounds like me".
      Otherwise this saves the correct ones and asks for the correction. */
  const checkAnswers = useCallback(async (): Promise<{ question: api.TrainingQuestion; wrongAnswer: string } | null> => {
    if (!selected || !allMarked || allCorrect) return null;
    setBusy(true);
    setError("");
    try {
      const out = await api.pickAnswers(selected.id, correctIds);
      if (out.needs_correction) {
        const wrong = answers.find((answer) => marked[answer.id] === "incorrect");
        return { question: selected, wrongAnswer: wrong?.text ?? "" };
      }
      await load();
      return null;
    } catch (err) {
      setError(errorText(err));
      return null;
    } finally {
      setBusy(false);
    }
  }, [allCorrect, allMarked, answers, correctIds, load, marked, selected]);

  /** The second tap: the answer that sounds like the expert; saves the picked example. */
  const chooseBest = useCallback(async (answerId: string): Promise<boolean> => {
    if (!selected || !allMarked || !allCorrect) return false;
    setBest(answerId);
    setBusy(true);
    setError("");
    try {
      await api.pickAnswers(selected.id, correctIds, answerId);
      await load();
      setNotice("Saved. Here are four new questions for you.");
      return true;
    } catch (err) {
      setError(errorText(err));
      return false;
    } finally {
      setBusy(false);
    }
  }, [allCorrect, allMarked, correctIds, load, selected]);

  /** The drifted answer is right: it becomes the approved one and the card goes. */
  const confirmDrift = useCallback(async (runId: string): Promise<boolean> => {
    if (busy) return false;
    setBusy(true);
    setError("");
    try {
      await api.confirmTestRun(runId);
      await load();
      setNotice("Saved. Your twin will answer this question this way from now on.");
      return true;
    } catch (err) {
      setError(errorText(err));
      return false;
    } finally {
      setBusy(false);
    }
  }, [busy, load]);

  return {
    status, error, notice, questions, count, drifts, selected, answers, answersStatus, marked, best, busy,
    allMarked, allCorrect, checkAnswers, chooseBest, confirmDrift, load, pickQuestion, markAnswer,
  };
}
