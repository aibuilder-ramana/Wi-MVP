"use client";
// The expert app's one header (owner, 2026-12-18: "a common header (user / expert)"):
// across the whole content area, the same height as the user app's, with the
// User | Expert switch at the right. Each screen keeps its own title row below it.
import { Logo } from "@/components/ui/Logo";
import { ViewSwitch } from "./ViewSwitch";

export function AppTopBar() {
  return (
    <header className="flex h-[52px] shrink-0 items-center gap-2 border-b border-border-subtle bg-surface-card px-4 lg:px-5">
      {/* A wide screen has the Wi mark in the menu; a phone shows it here. */}
      <span className="flex flex-1 items-center gap-2 lg:hidden">
        <Logo size={26} alt="" />
        <span className="text-[15px] font-semibold text-ink">Wi</span>
        <span className="rounded-pill bg-surface-subtle px-2 py-0.5 text-[11.5px] font-medium text-text-secondary">Expert</span>
      </span>
      <span className="hidden flex-1 lg:block" />
      <ViewSwitch />
    </header>
  );
}
