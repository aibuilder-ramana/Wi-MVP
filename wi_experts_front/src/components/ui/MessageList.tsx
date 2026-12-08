// design-system/components/MessageList/README.md
// The scrolling area of a chat: `chat-surface` grey, bubbles stacked with a small gap, newest at
// the bottom. The screen owns the scroll behaviour (src/lib/chats/use-thread-scroll.ts); this is
// the frame: it hands the scroll container a ref and holds a floating control (the "New messages" button).
"use client";

import type { ReactNode, Ref, UIEventHandler } from "react";

export function MessageList({
  children,
  scrollRef,
  onScroll,
  floating,
  top,
  label = "Messages",
}: {
  children: ReactNode;
  /** The scrolling element. */
  scrollRef?: Ref<HTMLDivElement>;
  onScroll?: UIEventHandler<HTMLDivElement>;
  /** Floats above the bottom edge, centred ("↓ New messages"). */
  floating?: ReactNode;
  /** Above the first message: a spinner while older messages load. */
  top?: ReactNode;
  /** Accessible name of the log. */
  label?: string;
}) {
  return (
    <div className="relative min-h-0 flex-1">
      <div
        ref={scrollRef}
        onScroll={onScroll}
        role="log"
        aria-label={label}
        aria-live="polite"
        aria-relevant="additions"
        className="absolute inset-0 overflow-y-auto overscroll-contain bg-chat-surface"
      >
        <div className="flex min-h-full flex-col justify-end gap-2 px-3 py-3">
          {top}
          {children}
        </div>
      </div>
      {floating}
    </div>
  );
}
