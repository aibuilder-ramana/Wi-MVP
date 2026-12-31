"use client";
// The expert app's one header (owner, 2026-12-18: "a common header (user / expert)",
// and no second title row on the tab screens): across the whole content area, the
// same height as the user app's. On a tab screen the screen's name and ⋮ are put in
// it (TopBarSlot, from ScreenHeader / ChatListHeader); the User | Expert switch is at
// the right. Other pages (an editor, a sub-page with Back) keep their own header below.
import { CreditBalance } from "@/components/Credits";
import { Logo } from "@/components/ui/Logo";
import { ViewSwitch } from "./ViewSwitch";

export function AppTopBar({ slotRef }: { slotRef: (el: HTMLElement | null) => void }) {
  return (
    <header className="flex h-[52px] shrink-0 items-center gap-2 border-b border-border-subtle bg-surface-card pl-4 pr-3 lg:pl-8 lg:pr-5">
      {/* A wide screen has the Wi mark in the menu; a phone shows it here. */}
      <Logo size={26} alt="" className="shrink-0 lg:hidden" />
      <div ref={slotRef} className="flex min-w-0 flex-1 items-center gap-1" />
      <CreditBalance />
      <ViewSwitch />
    </header>
  );
}
