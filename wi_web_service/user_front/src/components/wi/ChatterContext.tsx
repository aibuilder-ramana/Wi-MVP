"use client";
// Who is chatting (GET /api/chat/me): a signed-in member, a guest using the
// free messages, or a visitor who hasn't sent one yet. Read once when the app
// opens; the chat updates the free messages left after each answer.
import { createContext, useCallback, useContext, useEffect, useState, type ReactNode } from "react";
import { getChatMe, type ChatMe } from "@/lib/api/wi";

type Chatter = {
  me: ChatMe | null;
  /** After a guest's message: how many free ones are left (a visitor is a guest from then on). */
  setFreeLeft: (left: number) => void;
  /** Read who is chatting again: after signing in without a page load (expert sign-up). */
  refresh: () => void;
};

const ChatterContext = createContext<Chatter>({ me: null, setFreeLeft: () => {}, refresh: () => {} });

export function ChatterProvider({ children }: { children: ReactNode }) {
  const [me, setMe] = useState<ChatMe | null>(null);

  const refresh = useCallback(() => {
    getChatMe().then(setMe, () => {});   // without guests a visitor's 401 goes to /login (lib/api/client.ts)
  }, []);

  useEffect(refresh, [refresh]);

  const setFreeLeft = useCallback((left: number) => {
    setMe((was) => (was && was.kind !== "member" ? { ...was, kind: "guest", free_left: left } : was));
  }, []);

  return <ChatterContext.Provider value={{ me, setFreeLeft, refresh }}>{children}</ChatterContext.Provider>;
}

export function useChatter(): Chatter {
  return useContext(ChatterContext);
}

export function isMember(me: ChatMe | null): boolean {
  return me?.kind === "member";
}
