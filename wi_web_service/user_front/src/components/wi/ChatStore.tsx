"use client";
// The conversations, kept in memory for the whole visit (it lives in the app
// frame, WiShell, which stays mounted while you move between pages). Going
// from an expert chat back to the chat with Wi - or between two expert chats -
// shows what was already there at once, scrolled where you left it, and only
// refreshes quietly in the background instead of loading everything again.
import { createContext, useCallback, useContext, useEffect, useRef, useState, type ReactNode } from "react";
import type { ChatMessage as ExpertMessage, ExpertProfile } from "@/lib/api/experts";
import { getConversations, type ExpertCard, type WebChat, type WiButton } from "@/lib/api/wi";

/** One message in the chat with Wi, as the page shows it. */
export type WiChatMessage = {
  credits?: import("@/components/Credits").Receipt;
  creditError?: boolean;
  key: string;
  role: "user" | "wi";
  text: string;
  buttons?: WiButton[];
  used?: boolean;
  error?: boolean;
  expert?: ExpertCard;
  noExpert?: string;
  /** A reply just received: it is still appearing letter by letter. */
  reveal?: boolean;
};

let counter = 0;
/** Keys stay unique for the whole visit, across pages. */
export const nextKey = () => `m${++counter}`;

/** What one expert chat had when you left it. */
export type ExpertChatCache = { messages: ExpertMessage[]; profile: ExpertProfile | null; scrollTop?: number };

/** What the web chat had when you left it. */
export type WiChatCache = { messages: WiChatMessage[]; loaded: boolean; scrollTop?: number };

type Store = {
  /** The user's one web chat (its name, for the menu); null until their first message makes it. */
  webChat: WebChat | null;
  refreshWebChat: () => void;
  wiChat: (key: string) => WiChatCache | undefined;
  keepWiChat: (key: string, value: Partial<WiChatCache>) => void;
  expertChat: (chatId: string) => ExpertChatCache | undefined;
  keepExpertChat: (chatId: string, value: Partial<ExpertChatCache>) => void;
};

const StoreContext = createContext<Store | null>(null);

export function ChatStoreProvider({ children, enabled }: { children: ReactNode; enabled: boolean }) {
  const [webChat, setWebChat] = useState<WebChat | null>(null);
  const refreshWebChat = useCallback(() => {
    void getConversations().then((chats) => setWebChat(chats[0] ?? null), () => {});
  }, []);
  useEffect(() => {
    if (!enabled) return;
    const timer = window.setTimeout(refreshWebChat, 0);
    return () => window.clearTimeout(timer);
  }, [enabled, refreshWebChat]);
  const wiChats = useRef(new Map<string, WiChatCache>());
  const experts = useRef(new Map<string, ExpertChatCache>());

  const wiChat = useCallback((key: string) => wiChats.current.get(key), []);
  const keepWiChat = useCallback((key: string, value: Partial<WiChatCache>) => {
    const was = wiChats.current.get(key) ?? { messages: [], loaded: false };
    wiChats.current.set(key, { ...was, ...value });
  }, []);

  const expertChat = useCallback((chatId: string) => experts.current.get(chatId), []);
  const keepExpertChat = useCallback((chatId: string, value: Partial<ExpertChatCache>) => {
    const was = experts.current.get(chatId) ?? { messages: [], profile: null };
    experts.current.set(chatId, { ...was, ...value });
  }, []);

  return (
    <StoreContext.Provider value={{ webChat, refreshWebChat, wiChat, keepWiChat, expertChat, keepExpertChat }}>
      {children}
    </StoreContext.Provider>
  );
}

export function useChatStore(): Store {
  const store = useContext(StoreContext);
  if (!store) throw new Error("useChatStore outside ChatStoreProvider");
  return store;
}
