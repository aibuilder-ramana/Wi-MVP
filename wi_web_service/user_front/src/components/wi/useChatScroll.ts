"use client";
// How the chats scroll, the way ChatGPT's does:
// - opening a chat lands on its latest message;
// - sending pins your message near the top of the view, with room below for
//   the answer (the last turn is at least one screen tall), so a long answer
//   is read from its start instead of the view chasing its end;
// - new messages that arrive by themselves (WhatsApp, the expert) keep you at
//   the bottom only if you were already there;
// - away from the bottom, a "scroll to the latest" button shows.
import { useCallback, useEffect, useRef, useState } from "react";

const NEAR_BOTTOM_PX = 80;
const PIN_GAP_PX = 16;

export function useChatScroll() {
  const scrollRef = useRef<HTMLDivElement>(null);
  const pinRef = useRef<HTMLDivElement>(null);       // the message to pin (your latest)
  const pinNext = useRef(false);
  const landed = useRef(false);
  const [atBottom, setAtBottom] = useState(true);
  const atBottomRef = useRef(true);
  const [viewHeight, setViewHeight] = useState(0);

  useEffect(() => {
    const el = scrollRef.current;
    if (!el) return;
    const measure = () => {
      const bottom = el.scrollHeight - el.scrollTop - el.clientHeight < NEAR_BOTTOM_PX;
      atBottomRef.current = bottom;
      setAtBottom(bottom);
      setViewHeight(el.clientHeight);
    };
    measure();
    el.addEventListener("scroll", measure, { passive: true });
    const observer = new ResizeObserver(measure);
    observer.observe(el);
    return () => {
      el.removeEventListener("scroll", measure);
      observer.disconnect();
    };
  });

  const toBottom = useCallback((smooth = true) => {
    const el = scrollRef.current;
    if (el) el.scrollTo({ top: el.scrollHeight, behavior: smooth ? "smooth" : "auto" });
  }, []);

  /** Call right before adding your message: the next render pins it. */
  const pinOnNextRender = useCallback(() => {
    pinNext.current = true;
  }, []);

  /** After every render that changed the messages. */
  const afterMessages = useCallback(
    (count: number) => {
      const el = scrollRef.current;
      if (!el || count === 0) return;
      if (!landed.current) {
        landed.current = true;
        el.scrollTo({ top: el.scrollHeight });   // opening the chat: the latest message
        return;
      }
      if (pinNext.current && pinRef.current) {
        pinNext.current = false;
        const top = pinRef.current.getBoundingClientRect().top - el.getBoundingClientRect().top + el.scrollTop;
        el.scrollTo({ top: Math.max(0, top - PIN_GAP_PX), behavior: "smooth" });
      }
    },
    [],
  );

  /** Back on a chat you left: where you were, instead of landing at the end. */
  const restore = useCallback((top: number) => {
    const el = scrollRef.current;
    if (!el) return;
    landed.current = true;
    el.scrollTop = top;
  }, []);

  /** Messages that arrived by themselves: follow them only from the bottom. */
  const followIfAtBottom = useCallback(() => {
    if (atBottomRef.current) window.requestAnimationFrame(() => toBottom(false));
  }, [toBottom]);

  return { scrollRef, pinRef, atBottom, viewHeight, toBottom, pinOnNextRender, afterMessages, followIfAtBottom, restore };
}
