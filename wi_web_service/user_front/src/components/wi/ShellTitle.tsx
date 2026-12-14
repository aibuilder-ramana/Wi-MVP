"use client";
// What a page puts in the title bar (WiShell) instead of the route's name:
// the expert chat shows who you're talking to.
import { createContext, useContext, useEffect } from "react";

/** What a page puts in the title bar instead of the route's name (the expert chat: who you're talking to). */
export type ShellTitle = { title: string; subtitle?: string; initials?: string; pill?: string };
export const TitleContext = createContext<(title: ShellTitle | null) => void>(() => {});

export function useShellTitle(title: string, subtitle?: string, initials?: string, pill?: string): void {
  const set = useContext(TitleContext);
  useEffect(() => {
    set(title ? { title, subtitle, initials, pill } : null);
    return () => set(null);
  }, [set, title, subtitle, initials, pill]);
}

