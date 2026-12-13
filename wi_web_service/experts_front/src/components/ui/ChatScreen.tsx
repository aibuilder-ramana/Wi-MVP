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
    <div className="flex h-dvh w-full max-w-screen-mobile flex-col bg-chat-surface text-ink">
      {header}
      {banner}
      {children}
      {composer}
    </div>
  );
}
