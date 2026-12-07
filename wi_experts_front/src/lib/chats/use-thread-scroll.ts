"use client";
// The scroll behaviour of a chat (00-producto.md §5.3, E14 step 4):
//   - opens at the bottom;
//   - a new message while you are at the bottom keeps you at the bottom (also when a bubble grows,
//     e.g. the twin's spinner becomes its text); a message of mine always takes you down;
//   - a new message while you are reading older ones doesn't move you: `hasNew` turns on ("↓ New messages");
//   - near the top, `onNearTop` asks for older messages, and the view stays on the message you were reading.
import { useCallback, useEffect, useLayoutEffect, useRef, useState } from "react";

/** Distance from the bottom (px) that still counts as "at the bottom". */
const BOTTOM_SLACK = 48;
/** Distance from the top (px) that asks for older messages. */
const TOP_SLACK = 160;

export function useThreadScroll({
  ready,
  lastKey,
  lastIsMine,
  firstKey,
  hasOlder,
  onNearTop,
}: {
  /** The thread is loaded and drawn. */
  ready: boolean;
  /** Identity of the newest item (message id / outbox id): changes when something new is added at the bottom. */
  lastKey: string | null;
  /** The newest item is mine (just sent): always scroll to it. */
  lastIsMine: boolean;
  /** Seq of the oldest message: goes down when an older page is added at the top. */
  firstKey: number | null;
  hasOlder: boolean;
  onNearTop: () => void;
}) {
  const scrollRef = useRef<HTMLDivElement>(null);
  const stick = useRef(true);
  const lastHeight = useRef(0);
  const [atBottom, setAtBottom] = useState(true);
  const [hasNew, setHasNew] = useState(false);
  const nearTop = useRef(onNearTop);
  useEffect(() => {
    nearTop.current = onNearTop;
  }, [onNearTop]);

  const scrollToBottom = useCallback(() => {
    const el = scrollRef.current;
    if (!el) return;
    stick.current = true;
    el.scrollTop = el.scrollHeight;
    lastHeight.current = el.scrollHeight;
    setAtBottom(true);
    setHasNew(false);
  }, []);

  const onScroll = useCallback(() => {
    const el = scrollRef.current;
    if (!el) return;
    const near = el.scrollHeight - el.scrollTop - el.clientHeight <= BOTTOM_SLACK;
    stick.current = near;
    setAtBottom(near);
    if (near) setHasNew(false);
    if (el.scrollTop <= TOP_SLACK) nearTop.current();
  }, []);

  // Open at the bottom (before the first paint).
  const opened = useRef(false);
  useLayoutEffect(() => {
    if (!ready || opened.current) return;
    opened.current = true;
    scrollToBottom();
  }, [ready, scrollToBottom]);

  // Keep the bottom while bubbles grow, and remember the height (to keep the place when older ones arrive).
  useEffect(() => {
    const el = scrollRef.current;
    const content = el?.firstElementChild;
    if (!ready || !el || !content) return;
    lastHeight.current = el.scrollHeight;
    const observer = new ResizeObserver(() => {
      if (stick.current) el.scrollTop = el.scrollHeight;
      lastHeight.current = el.scrollHeight;
      const near = el.scrollHeight - el.scrollTop - el.clientHeight <= BOTTOM_SLACK;
      setAtBottom(near);
    });
    observer.observe(content);
    observer.observe(el);
    return () => observer.disconnect();
  }, [ready]);

  // Something new at the bottom.
  const seenLast = useRef<{ key: string | null } | null>(null);
  useLayoutEffect(() => {
    if (!ready) return;
    if (seenLast.current === null) {
      seenLast.current = { key: lastKey };
      return;
    }
    if (lastKey === seenLast.current.key) return;
    seenLast.current = { key: lastKey };
    if (lastKey === null) return;
    if (lastIsMine || stick.current) scrollToBottom();
    else setHasNew(true);
  }, [ready, lastKey, lastIsMine, scrollToBottom]);

  // Older messages were added at the top: stay on the message that was on screen.
  const seenFirst = useRef<number | null>(null);
  useLayoutEffect(() => {
    if (!ready) return;
    const el = scrollRef.current;
    if (seenFirst.current !== null && firstKey !== null && firstKey < seenFirst.current && el) {
      el.scrollTop += el.scrollHeight - lastHeight.current;
      lastHeight.current = el.scrollHeight;
    }
    seenFirst.current = firstKey;
  }, [ready, firstKey]);

  // A short thread with older messages still to load never scrolls: ask for them.
  useEffect(() => {
    const el = scrollRef.current;
    if (ready && hasOlder && el && el.scrollHeight <= el.clientHeight) nearTop.current();
  }, [ready, hasOlder, firstKey]);

  return { scrollRef, onScroll, atBottom, hasNew, scrollToBottom };
}
