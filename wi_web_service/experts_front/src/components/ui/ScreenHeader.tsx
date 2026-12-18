"use client";
// design-system/components/ScreenHeader/README.md
// Logo + header label + 6px progress bar. No "02 / 10" counters.
// The label is NOT the page title: don't repeat it in the h1.
//
// Deliberately NOT included: the mockup's fake browser bar ("Wi Experts" +
// beta.getwi.app/... + × to return to WhatsApp). That simulated the in-app
// browser chrome; the real browser provides it.
import { createContext, useContext, type ReactNode } from "react";
import { ArrowLeftIcon } from "./icons";
import { Logo } from "./Logo";
import { Menu, type MenuItem } from "./Menu";

/** What the app puts at the right of every screen header (owner, 2026-12-18: the User | Expert
 *  switch, top right, not in its own bar). Empty outside the app. */
export const HeaderEnd = createContext<ReactNode>(null);

export function ScreenHeader({
  label = "Building Your Wi",
  progress,
  logo = true,
  onBack,
  backLabel = "Back",
  menuItems = [],
  menuLabel = "Screen options",
}: {
  label?: string;
  /** The Wi mark next to the label. Off on the chats area's tab screens (Twin, Profile, Settings): title only. */
  logo?: boolean;
  /** A back arrow in place of the logo (the expert profile goes back to the chat). */
  onBack?: () => void;
  backLabel?: string;
  /** The screen's ⋮: rendered on the right, 44px. No items, no button. */
  menuItems?: MenuItem[];
  menuLabel?: string;
  /** 0–1. Omit to hide the bar. */
  progress?: number;
}) {
  const end = useContext(HeaderEnd);
  const pct = progress === undefined ? null : Math.round(Math.min(1, Math.max(0, progress)) * 100);
  return (
    <header className="flex flex-col gap-3.5 border-b border-border-subtle bg-surface-card px-5 pt-4 pb-4">
      <div className={onBack ? "-ml-2.5 flex min-h-touch items-center gap-1" : "flex min-h-touch items-center gap-2.5"}>
        {onBack ? (
          <button
            type="button"
            aria-label={backLabel}
            onClick={onBack}
            className="inline-flex min-h-touch min-w-touch shrink-0 items-center justify-center rounded-full text-ink hover:bg-tint-blue focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-brand-blue"
          >
            <ArrowLeftIcon size={24} />
          </button>
        ) : (
          logo && <Logo size={28} className="lg:hidden" />
        )}
        <span className="header-title flex-1 text-ink">{label}</span>
        {end}
        <Menu items={menuItems} label={menuLabel} />
      </div>
      {pct !== null && (
        <div
          role="progressbar"
          aria-label="Onboarding progress"
          aria-valuemin={0}
          aria-valuemax={100}
          aria-valuenow={pct}
          className="h-1.5 overflow-hidden rounded-pill bg-border-subtle lg:hidden"
        >
          <div
            className="h-1.5 rounded-pill bg-brand-blue transition-[width] duration-500"
            style={{ width: `${pct}%` }}
          />
        </div>
      )}
    </header>
  );
}
