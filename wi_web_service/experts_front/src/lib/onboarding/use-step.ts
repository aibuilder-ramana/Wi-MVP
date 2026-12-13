"use client";
import { useExpert } from "@/lib/expert/store";
import { stepInfo, type StepSlug } from "./steps";

export function useStepInfo(slug: StepSlug) {
  const state = useExpert();
  return stepInfo(slug, state.expert?.features)!;
}
