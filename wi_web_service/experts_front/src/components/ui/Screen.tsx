"use client";
// design-system/README.md › Layout: every web screen has three parts —
// header, scrolling content, sticky footer with the one main button.
//
// Two frames (owner, 2026-12-17: full page on a desktop, the shell stays put):
//   app    inside the expert app's layout (app/(app)/layout.tsx), which owns the
//          menu, the tab bar and the banners. A screen here is only its content
//          column: a navigation swaps this and nothing else.
//   focus  a page on its own (legal, the public page's fallbacks): on a wide
//          screen a panel on the left (FocusRail) and the page on the right.
import { createContext, useContext, type ReactNode } from "react";
import { FocusRail } from "@/components/app/FocusRail";
import { cn } from "./cn";

/** True inside the expert app's layout. */
export const AppFrame = createContext(false);

/** On the app's tab screens (Chats, Twin, Calendar, Profile, Settings): the place in the app's
 *  common header (AppTopBar) where the screen's name and ⋮ go, instead of a second header row
 *  (owner, 2026-12-18). Null elsewhere: the screen keeps its own header. */
export const TopBarSlot = createContext<HTMLElement | null>(null);

// Desktop footer: the buttons in a row on the right, the main one last (Linear,
// Stripe); a phone keeps the full-width stack.
const footerRow =
  "flex w-full flex-col gap-1 lg:flex-row-reverse lg:items-center lg:justify-start lg:gap-3 lg:[&>*]:w-auto lg:[&>*]:min-w-[168px]";

export function Screen({
  header,
  footer,
  flush = false,
  detail,
  wide = false,
  children,
}: {
  header?: ReactNode;
  /** The main button (and at most one quiet link under it). */
  footer?: ReactNode;
  /** Edge-to-edge content (a list of full-width rows): no padding, no gap. */
  flush?: boolean;
  /** A wide screen only: a pane on the right of the content (the open chat, two-pane chats). */
  detail?: ReactNode;
  /** A dashboard (two columns) gets 1040px; a page of rows or a form, 760px. */
  wide?: boolean;
  children: ReactNode;
}) {
  const inApp = useContext(AppFrame);

  if (inApp) {
    // One column for the header, the content and the footer, so their left edges line up.
    const col = wide ? "lg:max-w-[1040px]" : "lg:max-w-[760px]";
    const edge = wide ? "lg:[&>header]:px-[max(2.5rem,calc((100%-1040px)/2+2.5rem))]" : "lg:[&>header]:px-[max(2.5rem,calc((100%-760px)/2+2.5rem))]";
    return (
      <>
        <div className={detail
          ? "flex h-full w-full min-w-0 flex-1 flex-col lg:w-[380px] lg:flex-none lg:border-r lg:border-border-subtle"
          : cn("flex h-full w-full min-w-0 flex-1 flex-col", edge)}>
          {header}
          <div className="min-h-0 flex-1 overflow-y-auto overscroll-contain">
            <div className={flush ? cn("flex min-h-full flex-col", !detail && cn("sm:mx-auto sm:w-full sm:max-w-[600px]", col))
              : cn("flex min-h-full flex-col gap-5 p-5 sm:mx-auto sm:w-full sm:max-w-[600px] lg:gap-6 lg:px-10 lg:py-8", col)}>
              {children}
            </div>
          </div>
          {footer && (
            <footer className="flex flex-col gap-1 border-t border-border-subtle bg-surface-card px-5 pt-3 pb-4 shadow-footer lg:items-center lg:py-4 lg:shadow-none">
              <div className={cn(footerRow, "sm:mx-auto sm:max-w-[600px]", col, "lg:px-5")}>{footer}</div>
            </footer>
          )}
        </div>
        {detail && <section className="hidden min-w-0 flex-1 lg:flex">{detail}</section>}
      </>
    );
  }

  return (
    <div className="flex h-dvh w-full bg-surface-page text-ink lg:bg-surface-card">
      <aside className="hidden w-[38%] min-w-[360px] max-w-[500px] shrink-0 border-r border-border-subtle bg-surface-side lg:flex">
        <FocusRail />
      </aside>
      <div className="flex h-dvh w-full min-w-0 flex-1 flex-col lg:[&>header]:border-transparent lg:[&>header]:px-[max(3rem,calc((100%-600px)/2))] lg:[&>header]:pt-6">
        {header}
        <div className="min-h-0 flex-1 overflow-y-auto overscroll-contain">
          <div className={flush ? "flex min-h-full flex-col sm:mx-auto sm:w-full sm:max-w-[600px]"
            : "flex min-h-full flex-col gap-5 p-5 sm:mx-auto sm:w-full sm:max-w-[600px] lg:gap-6 lg:px-0 lg:pt-6 lg:pb-10"}>
            {children}
          </div>
        </div>
        {footer && (
          <footer className="flex flex-col gap-1 border-t border-border-subtle bg-surface-card px-5 pt-3 pb-4 shadow-footer lg:items-center lg:px-12 lg:py-5 lg:shadow-none">
            <div className={cn(footerRow, "sm:mx-auto sm:max-w-[600px]")}>{footer}</div>
          </footer>
        )}
      </div>
    </div>
  );
}

/** Screen title (one h1 per screen) + optional intro line. */
export function ScreenTitle({ title, intro }: { title: string; intro?: ReactNode }) {
  return (
    <div className="flex flex-col gap-2 animate-[wiPop_0.4s_ease-out]">
      <h1 className="h1 m-0 text-ink">{title}</h1>
      {intro && <p className="body-lg m-0 text-text-secondary">{intro}</p>}
    </div>
  );
}
