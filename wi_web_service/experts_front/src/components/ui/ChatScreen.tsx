// design-system/components/ChatScreen/README.md
// The frame of one chat: header on top, the message list filling the middle, the composer at the
// bottom. No footer (TabBar). Phone width, centred on wide screens, as tall as the visible screen.
import type { ReactNode } from "react";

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
  return (
    // A wide screen: a readable chat column, not a phone strip (owner, 2026-12-17).
    <div className="flex h-dvh w-full max-w-screen-mobile flex-col bg-chat-surface text-ink lg:max-w-[760px] lg:border-x lg:border-border-subtle">
      {header}
      {banner}
      {children}
      {composer}
    </div>
  );
}
