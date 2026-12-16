"use client";
// design-system/components/ChatScreen/README.md
// The frame of one chat: header on top, the message list filling the middle, the composer at the
// bottom. No footer (TabBar). Phone width, centred on wide screens, as tall as the visible screen.
import { createContext, useContext, type ReactNode } from "react";

/** Inside the desktop two-pane chats (app/chats): the chat fills its pane, and
 * its back arrow closes it (`close`) instead of leaving the page. Null elsewhere. */
export const ChatPane = createContext<{ close: () => void } | null>(null);

export function ChatScreen({
  header,
  banner,
  children,
  composer,
}: {
  /** ChatHeader. */
  header: ReactNode;
  /** Under the header: the "Connecting…" strip. */
  banner?: ReactNode;
  /** A MessageList (or a centred message when the chat can't be shown). */
  children: ReactNode;
  /** Composer. */
  composer?: ReactNode;
}) {
  const inPane = useContext(ChatPane) !== null;
  return (
    // A wide screen: a readable chat column, not a phone strip (owner, 2026-12-17);
    // in the two-pane chats, the whole right pane.
    <div className={inPane ? "flex h-full min-h-0 w-full flex-col bg-chat-surface text-ink"
      : "flex h-dvh w-full max-w-screen-mobile flex-col bg-chat-surface text-ink lg:max-w-[760px] lg:border-x lg:border-border-subtle"}>
      {header}
      {banner}
      {children}
      {composer}
    </div>
  );
}
