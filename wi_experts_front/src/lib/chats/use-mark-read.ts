"use client";
// "I read this chat" (00-producto.md §6.1): tell the server when this tab is visible and the newest message is on
// screen (also when a message finishes, e.g. the twin's spinner becomes text). The other side's ticks turn blue from it.
import { useEffect, useRef, useState } from "react";
import { markChatRead, type ChatThread } from "./store";

export function useTabVisible(): boolean {
  const [visible, setVisible] = useState(true);
  useEffect(() => {
    const update = () => setVisible(document.visibilityState === "visible");
    update();
    document.addEventListener("visibilitychange", update);
    return () => document.removeEventListener("visibilitychange", update);
  }, []);
  return visible;
}

export function useMarkRead(chatId: string, thread: ChatThread, atBottom: boolean) {
  const visible = useTabVisible();
  const newest = thread.messages[thread.messages.length - 1];
  const marked = useRef("");
  useEffect(() => {
    if (!newest || !visible || !atBottom) return;
    const key = `${newest.seq}:${newest.status}`;
    if (marked.current === key) return;
    marked.current = key;
    void markChatRead(chatId);
  }, [chatId, newest, visible, atBottom]);
}
