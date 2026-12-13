"use client";
// Who is looking at the chats area: the result of GET /api/chats/me, kept in memory.
//   loading      first request in flight
//   signed_out   no session (401)
//   unavailable  chats are off on this server (404 from the flag): the app behaves as before chats
//   error        anything else (network, 5xx)
//   ready        signed in; `isExpert` decides the footer and the Twin / Settings screens
import { useEffect, useSyncExternalStore } from "react";
import { ApiError } from "@/lib/api/client";
import { getChatsMe } from "@/lib/api/chats";
import { resetChatsState } from "./store";
import type { ChatsMe, MeTwin } from "./types";

export type SessionState =
  | { status: "loading" }
  | { status: "signed_out" }
  | { status: "unavailable" }
  | { status: "error"; error: string }
  | { status: "ready"; isExpert: boolean; me: ChatsMe };

const initialState: SessionState = { status: "loading" };

let state: SessionState = initialState;
let started = false;
let inFlight: Promise<void> | null = null;
const listeners = new Set<() => void>();

function setState(next: SessionState) {
  state = next;
  listeners.forEach((listener) => listener());
}

function subscribe(listener: () => void) {
  listeners.add(listener);
  return () => listeners.delete(listener);
}

/** Read /api/chats/me. One request at a time. */
export async function refreshSession(): Promise<void> {
  if (inFlight) return inFlight;
  inFlight = (async () => {
    try {
      const me = await getChatsMe();
      // Another person signed in on this tab: drop the previous one's chats.
      if (state.status === "ready" && state.me.user.id !== me.user.id) resetChatsState();
      setState({ status: "ready", isExpert: me.is_expert, me });
    } catch (error) {
      if (error instanceof ApiError && error.status === 401) {
        resetChatsState();
        setState({ status: "signed_out" });
      }
      else if (error instanceof ApiError && error.status === 404) setState({ status: "unavailable" });
      else setState({ status: "error", error: error instanceof Error ? error.message : "Something went wrong." });
    } finally {
      inFlight = null;
    }
  })();
  return inFlight;
}

/** After POST /api/chats/twin: keep the expert's global switch in sync. */
export function setSessionTwin(twin: MeTwin) {
  if (state.status === "ready") setState({ ...state, me: { ...state.me, twin } });
}

export function getSession(): SessionState {
  return state;
}

export function useSession(): SessionState {
  const snapshot = useSyncExternalStore(subscribe, () => state, () => initialState);
  useEffect(() => {
    if (!started) {
      started = true;
      void refreshSession();
    }
  }, []);
  return snapshot;
}
