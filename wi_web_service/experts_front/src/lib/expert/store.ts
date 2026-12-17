"use client";
// The expert's state, in memory and always from the server. Every write
// returns the full ExpertOut, so screens replace it instead of re-fetching.
// The old localStorage draft is gone: a reload re-reads /api/me/expert.
import { useEffect, useSyncExternalStore } from "react";
import { ApiError } from "@/lib/api/client";
import { getExpert, getMe } from "@/lib/api/expert";
import type { ExpertOut, MeResponse } from "@/lib/api/types";

export type ExpertStatus = "loading" | "signed_out" | "no_expert" | "ready" | "error";

export interface ExpertState {
  status: ExpertStatus;
  me: MeResponse | null;
  expert: ExpertOut | null;
  error: string | null;
}

const initialState: ExpertState = { status: "loading", me: null, expert: null, error: null };

let state: ExpertState = initialState;
let started = false;
let inFlight: Promise<void> | null = null;
const listeners = new Set<() => void>();

function emit() {
  listeners.forEach((listener) => listener());
}

function setState(next: ExpertState) {
  state = next;
  emit();
}

function subscribe(listener: () => void) {
  listeners.add(listener);
  return () => listeners.delete(listener);
}

/** Read /api/me + /api/me/expert and keep the result. One request at a time. */
export async function refresh(): Promise<void> {
  if (inFlight) return inFlight;
  inFlight = (async () => {
    try {
      const me = await getMe();
      const expert = await getExpert();
      setState({ status: expert ? "ready" : "no_expert", me, expert, error: null });
    } catch (error) {
      if (error instanceof ApiError && error.status === 401) {
        setState({ ...initialState, status: "signed_out" });
      } else {
        setState({
          ...state,
          status: "error",
          error: error instanceof Error ? error.message : "Something went wrong.",
        });
      }
    } finally {
      inFlight = null;
    }
  })();
  return inFlight;
}

/** After a 201/PATCH/PUT, every write returns the new expert. */
export function setExpert(expert: ExpertOut) {
  setState({ ...state, status: "ready", expert, error: null });
}

export function setMe(me: MeResponse) {
  setState({ ...state, me });
}

export function setNoExpert() {
  setState({ ...state, status: "no_expert", expert: null, error: null });
}

/** After logout or DELETE /api/me/expert. */
export function reset() {
  started = false;
  setState({ ...initialState, status: "signed_out" });
}

export function getExpertState(): ExpertState {
  return state;
}

/** The expert as already loaded, without asking the server (a page frame reads it:
 *  asking would send a signed-out visitor of /login to the sign-in screen). */
export function useLoadedExpert(): ExpertState {
  return useSyncExternalStore(subscribe, () => state, () => initialState);
}

export function useExpert(): ExpertState {
  const snapshot = useSyncExternalStore(subscribe, () => state, () => initialState);
  useEffect(() => {
    if (!started) {
      started = true;
      void refresh();
    }
  }, []);
  return snapshot;
}
