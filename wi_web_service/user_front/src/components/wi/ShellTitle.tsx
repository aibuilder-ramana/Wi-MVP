"use client";
// What a page puts in the title bar (WiShell) instead of the route's name:
// the expert chat shows who you're talking to.
import { createContext, useContext, useEffect } from "react";

/** What a page puts in the title bar instead of the route's name (the expert chat: who you're talking to). */
export type ShellTitle = {
  title: string; subtitle?: string; initials?: string; pill?: string; photo?: string;
  /** The title links here (the expert chat: the expert's public page, outside this app). */
  href?: string;
  /** One button at the right of the title bar (the expert chat: Book a consultation). */
  action?: { label: string; onClick: () => void };
};
export const TitleContext = createContext<(title: ShellTitle | null) => void>(() => {});

export function useShellTitle(
  title: string, subtitle?: string, initials?: string, pill?: string,
  more?: { href?: string; actionLabel?: string; onAction?: () => void; photo?: string },
): void {
  const set = useContext(TitleContext);
  const href = more?.href;
  const actionLabel = more?.actionLabel;
  const onAction = more?.onAction;   // keep it stable (useCallback): it is a dependency
  const photo = more?.photo;
  useEffect(() => {
    const action = actionLabel && onAction ? { label: actionLabel, onClick: onAction } : undefined;
    set(title ? { title, subtitle, initials, pill, photo, href, action } : null);
    return () => set(null);
  }, [set, title, subtitle, initials, pill, photo, href, actionLabel, onAction]);
}

