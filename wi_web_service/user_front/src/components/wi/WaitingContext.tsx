"use client";
// "Waiting on you": what Wi is waiting on the user for (open items), shared by
// the menu's count and the chat's panel. Read when the app opens, every
// POLL_MS while the tab is visible, and again after each message to Wi.
import { createContext, useCallback, useContext, useEffect, useState, type ReactNode } from "react";
import { getWaiting, type WiWaitingItem } from "@/lib/api/wi";

const POLL_MS = 30_000;

type Waiting = { items: WiWaitingItem[]; refresh: () => Promise<void> };

const WaitingContext = createContext<Waiting>({ items: [], refresh: async () => {} });

export function WaitingProvider({ children }: { children: ReactNode }) {
  const [items, setItems] = useState<WiWaitingItem[]>([]);
  const refresh = useCallback(async () => {
    try {
      setItems(await getWaiting());
    } catch {
      // The list is a convenience: the chat still works without it.
    }
  }, []);

  useEffect(() => {
    // The first read runs after mount, like every later poll.
    const first = window.setTimeout(() => void refresh(), 0);
    const timer = window.setInterval(() => {
      if (document.visibilityState === "visible") void refresh();
    }, POLL_MS);
    return () => {
      window.clearTimeout(first);
      window.clearInterval(timer);
    };
  }, [refresh]);

  return <WaitingContext.Provider value={{ items, refresh }}>{children}</WaitingContext.Provider>;
}

export function useWaiting(): Waiting {
  return useContext(WaitingContext);
}
