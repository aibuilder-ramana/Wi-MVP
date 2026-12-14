"use client";
// The conversations, kept in memory for the whole visit (it lives in the app
// frame, WiShell, which stays mounted while you move between pages). Going
// from an expert chat back to the chat with Wi - or between two expert chats -
// shows what was already there at once, scrolled where you left it, and only
// refreshes quietly in the background instead of loading everything again.
import { createContext, useCallback, useContext, useRef, useState, type Dispatch, type ReactNode, type SetStateAction } from "react";
import type { ChatMessage as ExpertMessage, ExpertProfile } from "@/lib/api/experts";
import type { ExpertCard, WiButton } from "@/lib/api/wi";

/** One message in the chat with Wi, as the page shows it. */
export type WiChatMessage = {
  key: string;
  role: "user" | "wi";
  text: string;
  buttons?: WiButton[];
  used?: boolean;
  error?: boolean;
  expert?: ExpertCard;
};

let counter = 0;
/** Keys stay unique for the whole visit, across pages. */
export const nextKey = () => `m${++counter}`;

/** What one expert chat had when you left it. */
export type ExpertChatCache = { messages: ExpertMessage[]; profile: ExpertProfile | null; scrollTop?: number };

type Store = {
  wiMessages: WiChatMessage[];
  setWiMessages: Dispatch<SetStateAction<WiChatMessage[]>>;
  wiLoaded: boolean;
  setWiLoaded: Dispatch<SetStateAction<boolean>>;
  wiScrollTop: React.MutableRefObject<number | null>;
  expertChat: (chatId: string) => ExpertChatCache | undefined;
  keepExpertChat: (chatId: string, value: Partial<ExpertChatCache>) => void;
};

const StoreContext = createContext<Store | null>(null);

export function ChatStoreProvider({ children }: { children: ReactNode }) {
  const [wiMessages, setWiMessages] = useState<WiChatMessage[]>([]);
  const [wiLoaded, setWiLoaded] = useState(false);
  const wiScrollTop = useRef<number | null>(null);
  const experts = useRef(new Map<string, ExpertChatCache>());

  const expertChat = useCallback((chatId: string) => experts.current.get(chatId), []);
  const keepExpertChat = useCallback((chatId: string, value: Partial<ExpertChatCache>) => {
    const was = experts.current.get(chatId) ?? { messages: [], profile: null };
    experts.current.set(chatId, { ...was, ...value });
  }, []);

  return (
    <StoreContext.Provider value={{ wiMessages, setWiMessages, wiLoaded, setWiLoaded, wiScrollTop, expertChat, keepExpertChat }}>
      {children}
    </StoreContext.Provider>
  );
}

export function useChatStore(): Store {
  const store = useContext(StoreContext);
  if (!store) throw new Error("useChatStore outside ChatStoreProvider");
  return store;
}
