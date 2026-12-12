// The Wi row (D35): the user's conversation with Wi, read once when a screen opens (no polling, no
// realtime). Used by the Wi chat (/chat?c=wi) and by the Wi row's preview in the chat list.
import { useCallback, useEffect, useState } from "react";
import { ApiError } from "@/lib/api/client";
import { getWiHistory, type WiHistoryMessage } from "@/lib/api/wi";

/** Where "Continue with Wi" goes: the user app's chat with Wi, at the site root (wi_front/src/app/page.tsx). */
export const WI_APP_PATH = "/";

export type WiHistory =
  | { status: "loading" }
  | { status: "ready"; messages: WiHistoryMessage[] }
  /** No messages yet, or no WhatsApp number (409): nothing to show. */
  | { status: "empty" }
  | { status: "error" };

export function useWiHistory(enabled = true): { history: WiHistory; reload: () => void } {
  const [history, setHistory] = useState<WiHistory>({ status: "loading" });
  const [attempt, setAttempt] = useState(0);

  useEffect(() => {
    if (!enabled) return;
    let live = true;
    getWiHistory().then(
      (messages) => live && setHistory(messages.length ? { status: "ready", messages } : { status: "empty" }),
      (error: unknown) =>
        live && setHistory(error instanceof ApiError && error.status === 409 ? { status: "empty" } : { status: "error" }),
    );
    return () => {
      live = false;
    };
  }, [enabled, attempt]);

  const reload = useCallback(() => {
    setHistory({ status: "loading" });
    setAttempt((n) => n + 1);
  }, []);
  return { history, reload };
}

/** One line of a message for the list: Markdown markup dropped, whitespace collapsed, cut with an ellipsis. */
export function previewOf(text: string, max = 120): string {
  const line = text.replace(/[*`]|^#+\s*/gm, "").replace(/\s+/g, " ").trim();
  return line.length <= max ? line : `${line.slice(0, max - 1).trimEnd()}…`;
}
