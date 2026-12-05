"use client";
import { stepInfo, type StepSlug } from "./steps";

export function useStepInfo(slug: StepSlug) {
  return stepInfo(slug)!;
}
